import os, datetime, io, hmac
import pandas as pd
import streamlit as st
from core import Store, new_days, calc, validate, STATES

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
    page=st.radio('Menú',['Registro mensual','Historial','Respaldos'])
    if url: st.success('Base de datos PostgreSQL conectada')
    else: st.warning('Modo local SQLite. No usar en Streamlit Cloud.')
    if password and st.button('Cerrar sesión'):
        st.session_state.clear(); st.rerun()

def excel_download(records,name):
    summaries=[]; details=[]
    for p,m,data,v,t in records:
        summaries.append({'Trabajador':p,'Período':m,'Valor HH':data['rate'],'Versión':v,**calc(data['rate'],data['days'])})
        details.extend({'Trabajador':p,'Período':m,**d} for d in data['days'])
    def safe(df):
        for col in df.select_dtypes(include=['object','string']).columns:
            df[col]=df[col].map(lambda x: "'"+x if isinstance(x,str) and x.startswith(('=','+','-','@')) else x)
        return df
    out=io.BytesIO()
    with pd.ExcelWriter(out,engine='openpyxl') as writer:
        safe(pd.DataFrame(summaries)).to_excel(writer,sheet_name='Resumen',index=False)
        safe(pd.DataFrame(details)).to_excel(writer,sheet_name='Asistencia',index=False)
    st.download_button('Descargar Excel',out.getvalue(),file_name=name,mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

if page=='Registro mensual':
    people=sorted({r[0] for r in rows},key=str.casefold)
    a,b,c=st.columns([2,1,1]); selected=a.selectbox('Trabajador',['+ Nuevo trabajador']+people,index=1 if people else 0)
    person=a.text_input('Nombre del trabajador').strip() if selected=='+ Nuevo trabajador' else selected
    from zoneinfo import ZoneInfo
    today=datetime.datetime.now(ZoneInfo('America/Santiago')).date()
    y=b.number_input('Año',2000,2100,today.year,step=1); m=c.selectbox('Mes',list(range(1,13)),index=today.month-1,format_func=lambda n:MONTHS[n-1]); period=f'{y:04d}-{m:02d}'
    if not person: st.info('Indica el trabajador para comenzar.'); st.stop()
    data,version,updated=db.get(person,period); basekey=f'{person}|{period}|{version}'
    if data is None:
        prior=next((r[2] for r in rows if r[0]==person and r[1]<period),None)
        default_hours=prior.get('default_hours',8.0) if prior else 8.0
        data={'rate':prior['rate'] if prior else 0,'default_hours':default_hours,'days':new_days(period,default_hours)}
    else: st.caption(f'Registro guardado · versión {version} · {updated[:10]} (UTC)')
    st.info('Registra los días y pulsa Guardar mes. Los cambios sin guardar no se conservan al cerrar. Los sábados y domingos parten como descanso; ajusta cada día según la jornada real.')
    a,b=st.columns(2)
    rate=a.number_input('Valor HH ($ CLP)',min_value=0,max_value=100000000,value=int(data['rate']),step=100,key='rate'+basekey)
    hours=b.number_input('Jornada de referencia (horas)',min_value=0.5,max_value=24.0,value=float(data.get('default_hours',8.0)),step=0.5,key='hours'+basekey)
    resetkey='reset'+basekey
    if st.button('Aplicar jornada de referencia a días no marcados como descanso'):
        st.session_state[resetkey]=st.session_state.get(resetkey,0)+1
        source=st.session_state.get('last'+basekey,data['days'])
        st.session_state['source'+basekey]=[{**d,'horas':hours if d['estado']!='Descanso' else 0.0} for d in source]
    source=st.session_state.get('source'+basekey,data['days'])
    df=pd.DataFrame(source); df.insert(1,'dia',[WEEK[datetime.date.fromisoformat(d).weekday()] for d in df.fecha])
    edited=st.data_editor(df,hide_index=True,num_rows='fixed',disabled=['fecha','dia'],key='editor'+basekey+str(st.session_state.get(resetkey,0)),use_container_width=True,height=480,column_config={'fecha':'Fecha','dia':'Día','estado':st.column_config.SelectboxColumn('Asistencia',options=STATES,required=True),'horas':st.column_config.NumberColumn('Horas programadas',min_value=0.0,max_value=24.0,step=0.25,required=True),'atraso':st.column_config.NumberColumn('Atraso (min)',min_value=0,max_value=1440,step=1,required=True),'observacion':'Observación'})
    days=edited.drop(columns='dia').fillna({'observacion':''}).to_dict('records'); st.session_state['last'+basekey]=days
    payload={'rate':int(rate),'default_hours':float(hours),'days':days}
    try: validate(period,rate,days); result=calc(rate,days)
    except Exception as e: st.error(str(e)); st.stop()
    st.subheader('Resumen del mes')
    if result['pendientes']: st.warning(f"{result['pendientes']} días sin registrar. El pago mostrado es parcial; no incluye días pendientes.")
    a,b,c,d=st.columns(4); a.metric('Días trabajados',result['trabajados']); b.metric('Días faltados',result['faltas']); c.metric('Horas de atraso',f"{result['horas_atraso']:.2f}"); d.metric('Horas efectivas',f"{result['horas_efectivas']:.2f}")
    a,b,c,d=st.columns(4); a.metric('Base registrada',clp(result['base'])); b.metric('Descuento faltas',clp(result['descuento_faltas'])); c.metric('Descuento atrasos',clp(result['descuento_atrasos'])); d.metric('Pago calculado',clp(result['pago']))
    st.caption('Cálculo bruto de horas registradas; no es liquidación legal ni incluye cotizaciones, impuestos, horas extra u otros conceptos.')
    if st.button('Guardar mes',type='primary'):
        try:
            v,warning=db.save(person,period,payload,version); st.session_state['flash']=(f'Mes {period} guardado (versión {v}).',warning); st.rerun()
        except Exception: st.error('No se guardó. Comprueba la conexión o recarga si hubo una modificación simultánea.')
    if version: excel_download([(person,period,data,version,updated)],f'asistencia_{period}.xlsx')
elif page=='Historial':
    st.subheader('Historial mensual')
    people=sorted({r[0] for r in rows}); person=st.selectbox('Trabajador',['Todos']+people); records=[r for r in rows if person=='Todos' or r[0]==person]
    if not records: st.info('Todavía no hay meses guardados.'); st.stop()
    st.dataframe(pd.DataFrame([{'Trabajador':p,'Período':m,'HH':d['rate'],'Trabajados':calc(d['rate'],d['days'])['trabajados'],'Faltas':calc(d['rate'],d['days'])['faltas'],'Atrasos (h)':calc(d['rate'],d['days'])['horas_atraso'],'Pendientes':calc(d['rate'],d['days'])['pendientes'],'Pago ($)':calc(d['rate'],d['days'])['pago'],'Versión':v} for p,m,d,v,t in records]),hide_index=True,use_container_width=True)
    excel_download(records,'historial_asistencia.xlsx')
    idx=st.selectbox('Consultar versiones de un registro',range(len(records)),format_func=lambda i:f'{records[i][0]} · {records[i][1]}'); p,m,*_=records[idx]; rev=db.revisions(p,m)
    idx=st.selectbox('Versión guardada',range(len(rev)),format_func=lambda i:f'Versión {rev[i][1]} · {rev[i][2]}'); d,v,t=rev[idx]; st.metric('Pago de esta versión',clp(calc(d['rate'],d['days'])['pago'])); st.dataframe(pd.DataFrame(d['days']),hide_index=True)
else:
    st.subheader('Respaldos'); st.write('Descarga una copia de todos los registros y sus versiones. Guárdala en un lugar seguro e independiente.')
    st.download_button('Descargar respaldo completo JSON',db.export(),file_name='respaldo_asistencia.json',mime='application/json')
    if rows: excel_download(rows,'respaldo_asistencia.xlsx')
    if not url: st.caption('También se genera una copia SQLite automática por cada guardado local.')
