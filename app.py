import os, datetime, io, hmac, hashlib, json
import pandas as pd
import streamlit as st
from attendance_payroll_engine import Store, new_days, calc, validate, STATES, DISCOUNT_TYPES, normalize_discounts, payment, correct_paid_holidays, DISCOUNT_MODES, DISCOUNT_COLS, recurring_for_month, stopped_discounts, merge_month_discounts, discount_update_payload, PAYMENT_MODES, payment_settings, discount_cascade_preview

st.set_page_config(page_title='Control de asistencia y pagos',page_icon='📋',layout='wide')
MONTHS=['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre']
WEEK=['Lun','Mar','Mié','Jue','Vie','Sáb','Dom']
def clp(n): return '$'+f'{n:,.0f}'.replace(',','.')
def secret(key):
    try: return st.secrets.get(key)
    except Exception: return None
url=os.environ.get('DATABASE_URL') or secret('DATABASE_URL')
mode=os.environ.get('STORAGE_MODE') or secret('STORAGE_MODE') or 'cloud'
password=os.environ.get('APP_PASSWORD') or secret('APP_PASSWORD')
st.title('Control de asistencia y pagos')
if mode not in ('cloud','local'):
    st.error('STORAGE_MODE inválido.'); st.stop()
if mode=='cloud' and (not url or not password):
    st.info('Configuración pendiente. Define DATABASE_URL y APP_PASSWORD en los Secrets de Streamlit. No se guardarán registros en almacenamiento temporal.'); st.stop()
if password and not st.session_state.get('authenticated'):
    with st.form('login'):
        entered=st.text_input('Contraseña de acceso',type='password')
        if st.form_submit_button('Ingresar'):
            if hmac.compare_digest(entered.encode(),str(password).encode()):
                st.session_state.authenticated=True; st.rerun()
            else: st.error('Contraseña incorrecta.')
    st.stop()
try: db=Store(url); rows=db.rows()
except Exception:
    st.error('No se pudo conectar a la base de datos. No se realizará un guardado alternativo.'); st.stop()
if 'flash' in st.session_state:
    msg,warning=st.session_state.pop('flash'); st.success(msg)
    if warning: st.warning(warning)
st.caption('Registro mensual · cálculo de horas · historial de pagos')
with st.sidebar:
    page=st.radio('Menú',['Registro mensual','Descuentos adicionales','Historial','Respaldos'])
    if url: st.success('Base de datos PostgreSQL conectada')
    else: st.warning('Modo local SQLite. No usar en Streamlit Cloud.')
    if password and st.button('Cerrar sesión'):
        st.session_state.clear(); st.rerun()

def excel_download(records,name):
    summaries=[]; details=[]; discounts=[]
    for p,m,data,v,t in records:
        summaries.append({'Trabajador':p,'Período':m,'Valor HH':data['rate'] if data.get('payment_mode','Por hora')=='Por hora' else None,'Versión':v,**payment(data)})
        details.extend({'Trabajador':p,'Período':m,**d} for d in data['days'])
        discounts.extend({'Trabajador':p,'Período':m,**d} for d in normalize_discounts(data.get('discounts',[])))
    def safe(df):
        for col in df.select_dtypes(include=['object','string']).columns:
            df[col]=df[col].map(lambda x: "'"+x if isinstance(x,str) and x.startswith(('=','+','-','@')) else x)
        return df
    out=io.BytesIO()
    with pd.ExcelWriter(out,engine='openpyxl') as writer:
        safe(pd.DataFrame(summaries)).to_excel(writer,sheet_name='Resumen',index=False)
        safe(pd.DataFrame(details)).to_excel(writer,sheet_name='Asistencia',index=False)
        safe(pd.DataFrame(discounts,columns=['Trabajador','Período','tipo','detalle','monto','modalidad','cuotas','cuota','id'])).to_excel(writer,sheet_name='Descuentos',index=False)
    st.download_button('Descargar Excel',out.getvalue(),file_name=name,mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

if page in ('Registro mensual','Descuentos adicionales'):
    people=sorted({r[0] for r in rows},key=str.casefold)
    options=['+ Nuevo trabajador']+people
    selected_after_save=st.session_state.pop('selected_after_save',None)
    if selected_after_save in options:
        st.session_state['shared_worker']=selected_after_save
    if st.session_state.get('shared_worker') not in options:
        st.session_state['shared_worker']=people[0] if people else options[0]
    a,b,c=st.columns([2,1,1])
    selected=a.selectbox('Trabajador',options,key='shared_worker')
    person=a.text_input('Nombre del trabajador',key='shared_new_worker').strip() if selected=='+ Nuevo trabajador' else selected
    from zoneinfo import ZoneInfo
    today=datetime.datetime.now(ZoneInfo('America/Santiago')).date()
    y=b.number_input('Año',2000,2100,today.year,step=1,key='shared_year'); m=c.selectbox('Mes',list(range(1,13)),index=today.month-1,format_func=lambda n:MONTHS[n-1],key='shared_month'); period=f'{y:04d}-{m:02d}'
    if not person: st.info('Indica el trabajador para comenzar.'); st.stop()
    data,version,updated=db.get(person,period); basekey=f'{person}|{period}|{version}'
    if data is None:
        prior=next((r[2] for r in rows if r[0]==person and r[1]<period),None)
        default_hours=prior.get('default_hours',8.0) if prior else 8.0
        data={'rate':prior['rate'] if prior else 0,'default_hours':default_hours,'days':new_days(period,default_hours),'discounts':[],'discount_stops':[],**payment_settings(prior)}
    else: st.caption(f'Registro guardado · versión {version} · {updated[:10]} (UTC)')
    st.caption(f'{person} · {MONTHS[m-1]} {y} · Los cambios se guardan por trabajador y período.')
    st.caption('Guarda los cambios antes de pasar a otra pestaña.')
    old_stops=data.get('discount_stops',[])
    scheduled=recurring_for_month(rows,person,period)
    initial,added,linked,conflicts=merge_month_discounts(data.get('discounts',[]),old_stops,scheduled)
    source_discounts=initial
    if added:
        st.success(f'{len(added)} descuento(s) recurrente(s) incorporado(s) automáticamente de meses anteriores. Guarda el mes para conservar el nuevo cálculo.')
    if linked:
        st.info(f'{len(linked)} descuento(s) manual(es) idéntico(s) vinculado(s) a sus cuotas o permanencias, sin sumar nuevamente el importe. Revisa antes de guardar.')
    if conflicts:
        st.warning('Hay descuentos manuales coincidentes con varias recurrencias. No se agregaron para evitar duplicar cobros. Revisa los conceptos antes de guardar.')
        st.dataframe(pd.DataFrame(conflicts).drop(columns='id'),hide_index=True)
    if page=='Descuentos adicionales':
        st.subheader('Préstamos y otros descuentos')
        st.caption('Monto mensual o por cuota. Elige Cuotas e indica el total; si ingresas un número de cuotas, se interpreta como Cuotas incluso si figura Único. Permanente se mantiene hasta eliminarlo de un mes y guardar. Único sin cuotas solo se aplica a este mes.')
        st.caption('Si omites un mes, la numeración avanza igualmente por calendario; revisa los meses omitidos. Abrir, recargar o volver a guardar un mes no aumenta la cuota. No hay cobro ni guardado automático.')
        st.info('Administra aquí todos los descuentos de esta persona. Se aplican al registro mensual del mismo trabajador. Los préstamos y permanentes se arrastran a meses posteriores.')
        # Regenerate widget identity when the persisted schedule changes, not on every rerun.
        signature=hashlib.sha256(json.dumps(initial,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:16]
        discount_key='discounts-v3|'+basekey+'|'+signature
        discount_df=pd.DataFrame(source_discounts,columns=DISCOUNT_COLS).astype({'id':'string','tipo':'string','detalle':'string','monto':'Int64','modalidad':'string','cuotas':'Int64','cuota':'Int64'})
        discount_df.insert(0,'eliminar',False)
        st.caption('Para borrar un descuento, marca la casilla Eliminar en su fila, confirma y pulsa Guardar descuentos.')
        edited_discounts=st.data_editor(discount_df,hide_index=True,num_rows='dynamic',disabled=['id','cuota'],key=discount_key,use_container_width=True,column_config={'eliminar':st.column_config.CheckboxColumn('Eliminar',default=False,help='Marca para quitar este descuento al guardar.'),'id':None,'tipo':st.column_config.SelectboxColumn('Concepto',options=DISCOUNT_TYPES,required=True),'detalle':st.column_config.TextColumn('Detalle'),'monto':st.column_config.NumberColumn('Monto mensual ($)',min_value=1,max_value=1000000000,step=1,required=True),'modalidad':st.column_config.SelectboxColumn('Modalidad',options=DISCOUNT_MODES,default='Único',required=True),'cuotas':st.column_config.NumberColumn('N° total cuotas',min_value=1,max_value=600,step=1),'cuota':st.column_config.NumberColumn('Cuota actual',format='%d')})
        remove_mask=edited_discounts['eliminar'].fillna(False).astype(bool)
        marked=edited_discounts.loc[remove_mask].drop(columns='eliminar')
        kept=edited_discounts.loc[~remove_mask].drop(columns='eliminar')
        raw_discounts=kept.astype(object).where(pd.notna(kept),None).to_dict('records')
        marked_rows=marked.astype(object).where(pd.notna(marked),None).to_dict('records')
        delete_count=int(remove_mask.sum())+max(0,len(initial)-len(edited_discounts))
        try:
            discounts=normalize_discounts(raw_discounts)
            previous_ids=[d['id'] for d in initial if d.get('id')]
            stops=stopped_discounts(previous_ids,old_stops,discounts)
            if set(stops)-set(old_stops):
                st.warning('Al guardar se finalizarán las series eliminadas desde este mes y se quitarán sus repeticiones vinculadas de los meses posteriores.')
            recurring=[{'Concepto':d['tipo'],'Detalle':d['detalle'],'Modalidad':d['modalidad'],'Cuota':f"{d['cuota']}/{d['cuotas']}" if d['modalidad']=='Cuotas' else 'Permanente','Cuotas restantes después del mes':d['cuotas']-d['cuota'] if d['modalidad']=='Cuotas' else '—','Monto mensual ($)':d['monto']} for d in discounts if d['modalidad']!='Único']
            if recurring: st.dataframe(pd.DataFrame(recurring),hide_index=True,use_container_width=True)
            payload=discount_update_payload(data,discounts,stops)
            result=payment(payload)
        except Exception as e: st.error(str(e)); st.stop()
        st.metric('Total descuentos adicionales del mes',clp(result['descuentos_adicionales']))
        pending_stops=set(stops)-set(old_stops)
        cascade_preview=discount_cascade_preview(rows,person,period,stops)
        requires_confirmation=bool(delete_count or pending_stops or cascade_preview)
        confirmed=True
        if requires_confirmation:
            st.warning('La eliminación quitará el descuento del mes seleccionado y todas sus repeticiones vinculadas en meses posteriores, incluso si están guardados. Se recalcularán sus pagos. No se tocarán otros descuentos, asistencia ni meses anteriores. Las versiones previas se conservan.')
            if marked_rows:
                st.dataframe(pd.DataFrame([{'Concepto':d.get('tipo'),'Detalle':d.get('detalle'),'Monto ($)':d.get('monto'),'Modalidad':d.get('modalidad')} for d in marked_rows]),hide_index=True,use_container_width=True)
            if cascade_preview:
                st.caption('Meses posteriores guardados que se corregirán:')
                st.dataframe(pd.DataFrame([{'Mes':d['period'],'Descuentos a quitar':d['count'],'Monto de descuentos a quitar ($)':d['amount']} for d in cascade_preview]),hide_index=True,use_container_width=True)
            confirmation_key=hashlib.sha256(json.dumps({'removed':marked_rows,'kept':raw_discounts,'stops':sorted(pending_stops),'count':delete_count,'cascade':cascade_preview},sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()[:20]
            confirmed=st.checkbox('Confirmo eliminar los descuentos indicados',key='confirm-delete|'+basekey+'|'+confirmation_key)
        prior_terminations={str(ident) for p,month,saved,v,t in rows if p==person and month<period for ident in saved.get('discount_stops',[])}
        if any(d.get('id') in prior_terminations for d in discounts):
            st.warning('Este mes guardado contiene descuentos que fueron finalizados en un mes anterior. Corresponde a una eliminación anterior a esta mejora. Puedes corregir desde el mes donde se eliminó originalmente, guardando y confirmando la eliminación de las repeticiones, o marcar aquí para eliminar.')
        if not version:
            st.caption('Al guardar descuentos de un mes nuevo, se crea un registro inicial con el calendario normal y la modalidad de pago y monto o valor HH del último mes anterior (o valor HH cero si no existe). Podrás completar asistencia después.')
        if conflicts: st.warning('Revisa las coincidencias antes de confirmar los descuentos.')
        if st.button('Guardar descuentos',type='primary',disabled=not confirmed):
            try:
                v,warning=db.save(person,period,payload,version,cascade_preview=cascade_preview)
                st.session_state['selected_after_save']=person
                suffix=f' Se corrigieron {len(cascade_preview)} meses posteriores.' if cascade_preview else ''
                st.session_state['flash']=(f'Descuentos de {person} guardados para {period} (versión {v}).'+suffix,warning)
                st.rerun()
            except Exception: st.error('No se guardaron los descuentos. Revisa la conexión o recarga si hubo una modificación simultánea.')
        st.subheader('Historial de descuentos de esta persona')
        history=[]
        for p,month,saved,v,t in rows:
            if p==person:
                for item in normalize_discounts(saved.get('discounts',[])):
                    history.append({'Período':month,'Concepto':item['tipo'],'Detalle':item['detalle'],'Modalidad':item['modalidad'],'Cuota':f"{item['cuota']}/{item['cuotas']}" if item['modalidad']=='Cuotas' else '—','Monto ($)':item['monto']})
        if history: st.dataframe(pd.DataFrame(history),hide_index=True,use_container_width=True)
        else: st.caption('Aún no hay descuentos guardados para esta persona.')
    else:
        st.info('Los meses nuevos parten con lunes a viernes trabajados, feriados nacionales de lunes a viernes pagados y sábados y domingos como descanso no pagado. Modifica únicamente las excepciones y pulsa Guardar mes. Los días futuros son una estimación. Los registros existentes se mantienen sin cambios.')
        st.subheader('Modalidad de pago')
        pay_mode=st.radio('Tipo de pago',PAYMENT_MODES,index=PAYMENT_MODES.index(data.get('payment_mode','Por hora')),horizontal=True,key='paymode'+basekey)
        a,b=st.columns(2)
        if pay_mode=='Monto fijo mensual':
            fixed_amount=a.number_input('Monto fijo mensual ($ CLP)',min_value=0,max_value=1000000000,value=int(data.get('fixed_amount',0)),step=1000,key='fixed'+basekey)
            rate=int(data['rate'])
            st.info('El monto base no cambia por faltas, atrasos, feriados ni cantidad de días del mes. Solo se restan los descuentos adicionales. La asistencia se registra únicamente como información.')
        else:
            fixed_amount=0
            rate=a.number_input('Valor HH ($ CLP)',min_value=0,max_value=100000000,value=int(data['rate']),step=100,key='rate'+basekey)
        hours=b.number_input('Jornada de referencia (horas)',min_value=0.5,max_value=24.0,value=float(data.get('default_hours',8.0)),step=0.5,key='hours'+basekey)
        resetkey='reset'+basekey
        if st.button('Aplicar jornada de referencia a días no marcados como descanso'):
            st.session_state[resetkey]=st.session_state.get(resetkey,0)+1
            source=st.session_state.get('last'+basekey,data['days'])
            st.session_state['source'+basekey]=[{**d,'horas':hours if d['estado']!='Descanso' else 0.0} for d in source]
        if any(d['estado']=='Sin registrar' for d in data['days']):
            if st.button('Completar días pendientes según calendario (sin cambiar días ya registrados)'):
                st.session_state[resetkey]=st.session_state.get(resetkey,0)+1
                source=st.session_state.get('last'+basekey,data['days'])
                defaults={d['fecha']:d for d in new_days(period,hours)}
                st.session_state['source'+basekey]=[{**d,**defaults[d['fecha']],'observacion':d['observacion'] or defaults[d['fecha']]['observacion']} if d['estado']=='Sin registrar' else d for d in source]
        if version:
            current=st.session_state.get('last'+basekey,data['days'])
            corrected=correct_paid_holidays(period,current,hours)
            if corrected!=current:
                st.caption('Hay feriados de lunes a viernes marcados como descanso o pendientes. Puedes corregirlos sin modificar faltas, atrasos ni otros días.')
                if st.button('Corregir feriados pagados de este mes'):
                    st.session_state[resetkey]=st.session_state.get(resetkey,0)+1
                    st.session_state['source'+basekey]=corrected
        source=st.session_state.get('source'+basekey,data['days'])
        df=pd.DataFrame(source); df.insert(1,'dia',[WEEK[datetime.date.fromisoformat(d).weekday()] for d in df.fecha])
        edited=st.data_editor(df,hide_index=True,num_rows='fixed',disabled=['fecha','dia'],key='editor'+basekey+str(st.session_state.get(resetkey,0)),use_container_width=True,height=480,column_config={'fecha':'Fecha','dia':'Día','estado':st.column_config.SelectboxColumn('Asistencia',options=STATES,required=True),'horas':st.column_config.NumberColumn('Horas programadas',min_value=0.0,max_value=24.0,step=0.25,required=True),'atraso':st.column_config.NumberColumn('Atraso (min)',min_value=0,max_value=1440,step=1,required=True),'observacion':'Observación'})
        days=edited.drop(columns='dia').fillna({'observacion':''}).to_dict('records'); st.session_state['last'+basekey]=days
        discounts=initial
        stops=old_stops
        st.subheader('Descuentos adicionales vinculados')
        if discounts:
            st.dataframe(pd.DataFrame([{'Concepto':d['tipo'],'Detalle':d['detalle'],'Modalidad':d['modalidad'],'Cuota':f"{d['cuota']}/{d['cuotas']}" if d['modalidad']=='Cuotas' else '—','Monto ($)':d['monto']} for d in discounts]),hide_index=True,use_container_width=True)
        else: st.caption('Sin descuentos adicionales para este mes.')
        st.caption('Para agregar, editar o finalizar descuentos, utiliza la pestaña Descuentos adicionales.')
        try:
            payload={**data,'rate':int(rate),'default_hours':float(hours),'days':days,'discounts':discounts,'discount_stops':stops,'payment_mode':pay_mode,'fixed_amount':int(fixed_amount)}
            validate(period,rate,days); result=payment(payload)
        except Exception as e: st.error(str(e)); st.stop()
        st.subheader('Resumen del mes')
        if result['pendientes'] and pay_mode=='Por hora': st.warning(f"{result['pendientes']} días sin registrar. El pago mostrado es parcial; no incluye días pendientes.")
        a,b,c,d=st.columns(4); a.metric('Días trabajados',result['trabajados']); b.metric('Días faltados',result['faltas']); c.metric('Horas de atraso',f"{result['horas_atraso']:.2f}"); d.metric('Horas efectivas',f"{result['horas_efectivas']:.2f}")
        a,b,c=st.columns(3); a.metric('Feriados pagados',result['feriados_pagados']); b.metric('Horas de feriados pagados',f"{result['horas_feriados_pagados']:.2f}"); c.metric('Total horas pagadas',f"{result['horas_pagadas']:.2f}" if pay_mode=='Por hora' else 'No aplica')
        a,b,c,d=st.columns(4); a.metric('Monto fijo mensual' if pay_mode=='Monto fijo mensual' else 'Base registrada',clp(result['base'])); b.metric('Descuento faltas',clp(result['descuento_faltas'])); c.metric('Descuento atrasos',clp(result['descuento_atrasos'])); d.metric('Pago calculado',clp(result['pago']))
        a,b,c=st.columns(3); a.metric('Pago antes de otros descuentos',clp(result['pago'])); b.metric('Préstamos y otros descuentos',clp(result['descuentos_adicionales'])); c.metric('Pago final calculado',clp(result['pago_final']))
        if result['saldo_no_descontado']: st.warning(f"Descuentos superiores al pago: {clp(result['saldo_no_descontado'])} sin descontar. No se arrastra automáticamente al mes siguiente; las cuotas muestran la programación por calendario, no una confirmación de cobro.")
        st.caption('Estimación según modalidad de pago y descuentos ingresados; no es liquidación legal ni calcula cotizaciones, impuestos u horas extra. Verifica que los descuentos estén autorizados y sean procedentes.')
        if st.button('Guardar mes',type='primary'):
            try:
                v,warning=db.save(person,period,payload,version); st.session_state['selected_after_save']=person; st.session_state['flash']=(f'Mes {period} guardado (versión {v}).',warning); st.rerun()
            except Exception: st.error('No se guardó. Comprueba la conexión o recarga si hubo una modificación simultánea.')
        if version: excel_download([(person,period,data,version,updated)],f'asistencia_{period}.xlsx')
elif page=='Historial':
    st.subheader('Historial mensual')
    people=sorted({r[0] for r in rows}); person=st.selectbox('Trabajador',['Todos']+people); records=[r for r in rows if person=='Todos' or r[0]==person]
    if not records: st.info('Todavía no hay meses guardados.'); st.stop()
    st.dataframe(pd.DataFrame([{'Trabajador':p,'Período':m,'Modalidad de pago':d.get('payment_mode','Por hora'),'Monto fijo ($)':d.get('fixed_amount',0) if d.get('payment_mode')=='Monto fijo mensual' else None,'HH':d['rate'] if d.get('payment_mode','Por hora')=='Por hora' else None,'Trabajados':calc(d['rate'],d['days'])['trabajados'],'Faltas':calc(d['rate'],d['days'])['faltas'],'Feriados pagados':payment(d)['feriados_pagados'],'Atrasos (h)':calc(d['rate'],d['days'])['horas_atraso'],'Pendientes':calc(d['rate'],d['days'])['pendientes'],'Descuentos adicionales ($)':payment(d)['descuentos_adicionales'],'Pago final ($)':payment(d)['pago_final'],'Saldo no descontado ($)':payment(d)['saldo_no_descontado'],'Versión':v} for p,m,d,v,t in records]),hide_index=True,use_container_width=True)
    excel_download(records,'historial_asistencia.xlsx')
    idx=st.selectbox('Consultar versiones de un registro',range(len(records)),format_func=lambda i:f'{records[i][0]} · {records[i][1]}'); p,m,*_=records[idx]; rev=db.revisions(p,m)
    idx=st.selectbox('Versión guardada',range(len(rev)),format_func=lambda i:f'Versión {rev[i][1]} · {rev[i][2]}'); d,v,t=rev[idx]; st.caption(f"Modalidad de pago: {d.get('payment_mode','Por hora')}"); st.metric('Pago final de esta versión',clp(payment(d)['pago_final'])); st.dataframe(pd.DataFrame(d['days']),hide_index=True)
    if d.get('discounts'): st.dataframe(pd.DataFrame(normalize_discounts(d['discounts'])).drop(columns='id'),hide_index=True)
else:
    st.subheader('Respaldos'); st.write('Descarga una copia de todos los registros y sus versiones. Guárdala en un lugar seguro e independiente.')
    st.download_button('Descargar respaldo completo JSON',db.export(),file_name='respaldo_asistencia.json',mime='application/json')
    if rows: excel_download(rows,'respaldo_asistencia.xlsx')
    if not url: st.caption('También se genera una copia SQLite automática por cada guardado local.')
