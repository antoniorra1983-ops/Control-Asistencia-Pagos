import calendar
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import json, sqlite3, os, uuid
from pathlib import Path

STATES = ['Sin registrar', 'Trabajado', 'Falta', 'Descanso', 'Permiso pagado', 'Feriado pagado']

def new_days(period, hours=8):
    import holidays
    y,m=map(int,period.split('-'))
    feriados=holidays.country_holidays('CL',years=y,language='es')
    rows=[]
    for d in range(1,calendar.monthrange(y,m)[1]+1):
        fecha=date(y,m,d)
        descanso=fecha.weekday()>=5
        estado='Descanso' if descanso else ('Feriado pagado' if fecha in feriados else 'Trabajado')
        rows.append(dict(fecha=fecha.isoformat(),estado=estado,horas=0.0 if descanso else float(hours),atraso=0,observacion=feriados.get(fecha,'') or ''))
    return rows

def correct_paid_holidays(period, days, hours):
    defaults={d['fecha']:d for d in new_days(period,hours) if d['estado']=='Feriado pagado'}
    return [{**d,'estado':'Feriado pagado','horas':float(d['horas']) if float(d['horas'])>0 else float(hours),'atraso':0,'observacion':d['observacion'] or defaults[d['fecha']]['observacion']} if d['fecha'] in defaults and d['estado'] in ('Descanso','Sin registrar') else dict(d) for d in days]

DISCOUNT_TYPES=['Préstamo','Anticipo','Otro']
DISCOUNT_MODES=['Único','Cuotas','Permanente']
DISCOUNT_COLS=['id','tipo','detalle','monto','modalidad','cuotas','cuota']

def positive_int(raw, name, maximum):
    try:
        n=Decimal(str(raw))
        if not n.is_finite() or not 1<=n<=maximum or n!=int(n): raise ValueError()
        return int(n)
    except Exception:
        raise ValueError(f'{name}: ingresa un número entero entre 1 y {maximum}.')

def normalize_discounts(items):
    result=[]; seen=set()
    for item in items:
        kind=str(item.get('tipo') or '').strip()
        note=str(item.get('detalle') or '').strip()
        raw=item.get('monto')
        if not kind and not note and (raw is None or raw==0) and not item.get('id') and not item.get('cuotas'): continue
        if kind not in DISCOUNT_TYPES: raise ValueError('Selecciona un tipo de descuento.')
        amount=positive_int(raw,'Monto del descuento',1000000000)
        if kind=='Otro' and not note: raise ValueError('Describe el concepto de otros descuentos.')
        mode=str(item.get('modalidad') or 'Único')
        if mode=='Único' and item.get('cuotas') not in (None,'',0): mode='Cuotas'
        if mode not in DISCOUNT_MODES: raise ValueError('Selecciona una modalidad de descuento.')
        ident=str(item.get('id') or '')
        total=None; current=None
        if mode=='Cuotas':
            total=positive_int(item.get('cuotas'),'Número de cuotas',600)
            current=positive_int(item.get('cuota') or 1,'Cuota actual',total)
        if mode!='Único':
            ident=ident or uuid.uuid4().hex
            if ident in seen: raise ValueError('Descuento recurrente duplicado.')
            seen.add(ident)
        else:
            ident=None
        result.append(dict(id=ident,tipo=kind,detalle=note,monto=amount,modalidad=mode,cuotas=total,cuota=current))
    return result

def month_index(period):
    y,m=map(int,period.split('-'))
    return y*12+m-1

def recurring_for_month(rows, person, period):
    # Cada registro mensual guardado es una instantánea; las bajas son eventos explícitos.
    # Ignorar meses posteriores y nunca alterar un registro histórico al consultarlo.
    latest={}; terminated=set()
    for p,m,data,v,t in sorted(rows,key=lambda r:r[1]):
        if p!=person or m>=period: continue
        for ident in data.get('discount_stops',[]):
            ident=str(ident)
            terminated.add(ident)
            latest.pop(ident,None)
        for d in normalize_discounts(data.get('discounts',[])):
            if d['id'] and d['id'] not in terminated:
                latest[d['id']]=(m,d)
    result=[]
    for m,d in latest.values():
        if d is None: continue
        if d['modalidad']=='Cuotas':
            current=d['cuota']+month_index(period)-month_index(m)
            if current>d['cuotas']: continue
            d={**d,'cuota':current}
        result.append(dict(d))
    return result

def merge_month_discounts(saved, stops, scheduled):
    """Prepare editable snapshot, preserving saved items and explicit terminations."""
    existing=normalize_discounts(saved)
    active={d['id'] for d in existing if d['id']}
    blocked=set(stops)
    added=[]; linked=[]; conflicts=[]
    def signature(d):
        return (d['tipo'],d['detalle'].strip().casefold(),d['monto'])
    candidates=[d for d in scheduled if d['id'] not in active|blocked]
    for d in candidates:
        matches=[i for i,row in enumerate(existing) if row['modalidad']=='Único' and signature(row)==signature(d)]
        if matches:
            same=[x for x in candidates if signature(x)==signature(d)]
            if len(matches)==1 and len(same)==1:
                existing[matches[0]]=dict(d); linked.append(d)
            else:
                conflicts.append(d)
        else:
            existing.append(dict(d)); added.append(d)
        active.add(d['id'])
    return existing,added,linked,conflicts

def stopped_discounts(previous_ids, prior_stops, current):
    active={d['id'] for d in current if d.get('id')}
    return sorted((set(previous_ids)|set(prior_stops))-active)

def discount_cascade_preview(rows, person, period, series_ids):
    """Only linked occurrences for the same worker and later periods."""
    ids=set(series_ids)
    result=[]
    for p,m,data,v,t in sorted(rows,key=lambda r:r[1]):
        if p!=person or m<=period: continue
        removed=[d for d in data.get('discounts',[]) if d.get('id') in ids]
        if removed:
            result.append({'period':m,'version':v,'count':len(removed),'amount':sum(d['monto'] for d in removed)})
    return result

def discount_update_payload(data, discounts, stops):
    """Update only discount fields; preserve attendance, rate and other metadata."""
    clean=normalize_discounts(discounts)
    return {**data,'discounts':clean,'discount_stops':stopped_discounts([],stops,clean)}

PAYMENT_MODES=['Por hora','Monto fijo mensual']

def payment_settings(data):
    data=data or {}
    mode=data.get('payment_mode','Por hora')
    if mode not in PAYMENT_MODES: raise ValueError('Modalidad de pago inválida.')
    fixed=data.get('fixed_amount',0)
    if mode=='Monto fijo mensual':
        fixed=positive_int(fixed,'Monto fijo mensual',1000000000)
    else:
        fixed=0
    return {'payment_mode':mode,'fixed_amount':fixed}

def payment(data):
    settings=payment_settings(data)
    result=calc(data['rate'],data['days'])
    result.update(modalidad_pago=settings['payment_mode'],monto_fijo=settings['fixed_amount'])
    if settings['payment_mode']=='Monto fijo mensual':
        fixed=settings['fixed_amount']
        result.update(base=fixed,base_programada=fixed,descuento_faltas=0,descuento_atrasos=0,pago=fixed,horas_pagadas=None)
    total=sum(d['monto'] for d in normalize_discounts(data.get('discounts',[])))
    result.update(descuentos_adicionales=total,pago_final=max(0,result['pago']-total),saldo_no_descontado=max(0,total-result['pago']))
    return result


def validate(period, rate, days):
    if not 0 <= Decimal(str(rate)) <= 100000000: raise ValueError('Valor HH fuera de rango.')
    y,m=map(int,period.split('-'))
    if [d['fecha'] for d in days] != [date(y,m,d).isoformat() for d in range(1,calendar.monthrange(y,m)[1]+1)]: raise ValueError('Fechas del período inválidas.')
    for d in days:
        h=Decimal(str(d['horas'])); late=Decimal(str(d['atraso']))
        if d['estado'] not in STATES or not 0 <= h <= 24 or not 0 <= late <= h*60 or late != int(late): raise ValueError(f"Datos inválidos en {d['fecha']}.")
        if d['estado'] != 'Trabajado' and late: raise ValueError(f"Solo los días trabajados admiten atrasos: {d['fecha']}.")
        if d['estado'] in ('Trabajado','Falta','Permiso pagado','Feriado pagado') and h<=0: raise ValueError(f"Indica las horas programadas de {d['fecha']}.")
        if d['estado']=='Descanso' and h != 0: raise ValueError(f"Un descanso debe tener cero horas: {d['fecha']}.")

def calc(rate,days):
    D=lambda x: Decimal(str(x))
    money=lambda x: int(x.quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    total=lambda states: sum((D(d['horas']) for d in days if d['estado'] in states),Decimal(0))
    count=lambda s: sum(d['estado']==s for d in days)
    rate=D(rate); reg=total(['Trabajado','Falta','Permiso pagado','Feriado pagado']); absent=total(['Falta']); late=sum((D(d['atraso']) for d in days if d['estado']=='Trabajado'),Decimal(0))/60
    base=money(reg*rate); faltas=money(absent*rate); atrasos=money(late*rate)
    return dict(programados=sum(d['estado']!='Descanso' and D(d['horas'])>0 for d in days), trabajados=count('Trabajado'), faltas=count('Falta'), pendientes=count('Sin registrar'), permisos=count('Permiso pagado'), feriados_pagados=count('Feriado pagado'), horas_feriados_pagados=float(total(['Feriado pagado'])), horas_atraso=float(late), horas_efectivas=float(total(['Trabajado'])-late), horas_pagadas=float(reg-absent-late), base=base, descuento_faltas=faltas, descuento_atrasos=atrasos, pago=base-faltas-atrasos, base_programada=money(total(['Trabajado','Falta','Permiso pagado','Feriado pagado','Sin registrar'])*rate))

class Store:
    def __init__(self, url=None, path=None):
        self.url=url; self.path=Path(path or os.environ.get('ATTENDANCE_DB',str(Path.home()/'.control_asistencia'/'asistencia.sqlite3'))).expanduser()
        if not url: self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:
            c.execute('CREATE TABLE IF NOT EXISTS periods (person TEXT NOT NULL, period TEXT NOT NULL, payload TEXT NOT NULL, version INTEGER NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(person,period))')
            c.execute('CREATE TABLE IF NOT EXISTS revisions (person TEXT NOT NULL, period TEXT NOT NULL, payload TEXT NOT NULL, version INTEGER NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(person,period,version))')
    def connect(self):
        if self.url:
            import psycopg
            return psycopg.connect(self.url,connect_timeout=10)
        return sqlite3.connect(self.path,timeout=15)
    def sql(self,s): return s.replace('?', '%s') if self.url else s
    def get(self,person,period):
        with self.connect() as c:
            row=c.execute(self.sql('SELECT payload,version,updated FROM periods WHERE person=? AND period=?'),(person,period)).fetchone()
        return (json.loads(row[0]),row[1],row[2]) if row else (None,0,None)
    def rows(self):
        with self.connect() as c: rows=c.execute('SELECT person,period,payload,version,updated FROM periods ORDER BY period DESC,person').fetchall()
        return [(p,m,json.loads(data),v,t) for p,m,data,v,t in rows]
    def revisions(self,person,period):
        with self.connect() as c: rows=c.execute(self.sql('SELECT payload,version,updated FROM revisions WHERE person=? AND period=? ORDER BY version DESC'),(person,period)).fetchall()
        return [(json.loads(data),v,t) for data,v,t in rows]
    def export(self):
        with self.connect() as c: rows=c.execute('SELECT person,period,payload,version,updated FROM revisions ORDER BY person,period,version').fetchall()
        return json.dumps({'format':1,'revisions':[dict(person=p,period=m,data=json.loads(data),version=v,updated=t) for p,m,data,v,t in rows]},ensure_ascii=False,indent=2).encode('utf-8')
    def save(self,person,period,data,expected,cascade_preview=None):
        person=person.strip()
        if not person: raise ValueError('Indica el nombre del trabajador.')
        validate(period,data['rate'],data['days'])
        data={**data,**payment_settings(data),'discounts':normalize_discounts(data.get('discounts',[]))}
        data['discount_stops']=stopped_discounts([],data.get('discount_stops',[]),data['discounts'])
        payload=json.dumps(data,ensure_ascii=False,allow_nan=False); now=datetime.now(timezone.utc).isoformat(); v=expected+1
        with self.connect() as c:
            # Serialize writes for the same worker, including newly created periods.
            if self.url:
                c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(person,))
            else:
                c.execute('BEGIN IMMEDIATE')
            existing_rows=c.execute(self.sql('SELECT period,payload,version,updated FROM periods WHERE person=? ORDER BY period'),(person,)).fetchall()
            snapshots=[(person,m,json.loads(raw),ver,t) for m,raw,ver,t in existing_rows]
            stored=next((d for p,m,d,ver,t in snapshots if m==period),{})
            prior_stops={str(i) for p,m,d,ver,t in snapshots if m<period for i in d.get('discount_stops',[])}
            existing_ids={d.get('id') for d in stored.get('discounts',[]) if d.get('id')}
            submitted_ids={d['id'] for d in data['discounts'] if d['id']}
            if (submitted_ids-existing_ids)&prior_stops:
                raise ValueError('Un descuento fue eliminado en otro mes. Recarga antes de guardar.')
            cascade_ids=set(data['discount_stops']) if cascade_preview is not None else set()
            actual_preview=discount_cascade_preview(snapshots,person,period,cascade_ids)
            if cascade_preview is not None and actual_preview!=cascade_preview:
                raise ValueError('Cambió un mes posterior. Recarga y confirma nuevamente.')
            if expected==0:
                cur=c.execute(self.sql('INSERT INTO periods VALUES (?,?,?,?,?) ON CONFLICT(person,period) DO NOTHING'),(person,period,payload,v,now))
            else:
                cur=c.execute(self.sql('UPDATE periods SET payload=?,version=?,updated=? WHERE person=? AND period=? AND version=?'),(payload,v,now,person,period,expected))
            if cur.rowcount!=1: raise ValueError('El registro cambió en otra sesión. Recarga antes de guardar.')
            c.execute(self.sql('INSERT INTO revisions VALUES (?,?,?,?,?)'),(person,period,payload,v,now))
            for impact in actual_preview:
                m=impact['period']; previous_version=impact['version']
                future=next(d for p,pm,d,ver,t in snapshots if pm==m)
                corrected={**future,'discounts':[d for d in future.get('discounts',[]) if d.get('id') not in cascade_ids]}
                new_payload=json.dumps(corrected,ensure_ascii=False,allow_nan=False)
                next_version=previous_version+1
                cur=c.execute(self.sql('UPDATE periods SET payload=?,version=?,updated=? WHERE person=? AND period=? AND version=?'),(new_payload,next_version,now,person,m,previous_version))
                if cur.rowcount!=1: raise ValueError('Un mes posterior cambió. No se guardó ninguna eliminación.')
                c.execute(self.sql('INSERT INTO revisions VALUES (?,?,?,?,?)'),(person,m,new_payload,next_version,now))
        warning=None
        if not self.url:
            try:
                folder=Path(os.environ.get('ATTENDANCE_BACKUPS',str(self.path.parent/'respaldos'))).expanduser(); folder.mkdir(parents=True,exist_ok=True)
                target=folder/f"asistencia_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}.sqlite3"
                with sqlite3.connect(self.path) as src, sqlite3.connect(target) as dst: src.backup(dst)
            except Exception: warning='Guardado correcto, pero falló el respaldo local.'
        return v,warning
