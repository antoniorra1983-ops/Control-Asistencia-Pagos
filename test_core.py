import unittest, tempfile
from pathlib import Path
from attendance_payroll_engine import new_days, payment, normalize_discounts, Store, correct_paid_holidays, validate, recurring_for_month, stopped_discounts, merge_month_discounts, discount_update_payload, payment_settings, discount_cascade_preview

class TestPayroll(unittest.TestCase):
    def test_calendar(self):
        d={x['fecha']:x for x in new_days('2026-12')}
        self.assertEqual(d['2026-12-08']['estado'],'Feriado pagado')
        self.assertEqual(d['2026-12-25']['estado'],'Feriado pagado')
        self.assertEqual(d['2026-12-05']['estado'],'Descanso')
        self.assertEqual(d['2026-12-07']['estado'],'Trabajado')
    def test_paid_holidays(self):
        days=new_days('2026-12',8)
        validate('2026-12',5000,days)
        r=payment({'rate':5000,'days':days})
        self.assertEqual(r['feriados_pagados'],2)
        self.assertEqual(r['horas_feriados_pagados'],16)
        self.assertEqual(r['horas_pagadas'],184)
        self.assertEqual(r['horas_efectivas'],168)
        self.assertEqual(r['pago_final'],920000)
        old=[{**d,'estado':'Descanso','horas':0.0} if d['fecha']=='2026-12-08' else d for d in days]
        self.assertEqual(payment({'rate':5000,'days':old})['pago_final'],880000)
        fixed=correct_paid_holidays('2026-12',old,8)
        self.assertEqual(fixed,days)
        self.assertEqual(old[7]['estado'],'Descanso')
        weekend={d['fecha']:d for d in new_days('2026-09')}
        self.assertEqual(weekend['2026-09-19']['estado'],'Descanso')
        self.assertEqual(weekend['2026-09-19']['horas'],0)
    def test_recurring_discounts(self):
        data={'rate':5000,'days':new_days('2026-12'),'discounts':[
            {'tipo':'Préstamo','detalle':'Crédito','monto':50000,'modalidad':'Cuotas','cuotas':3},
            {'tipo':'Otro','detalle':'Permanente','monto':10000,'modalidad':'Permanente'},
            {'tipo':'Anticipo','detalle':'','monto':20000}]}
        with tempfile.TemporaryDirectory() as tmp:
            db=Store(path=Path(tmp)/'test.sqlite3')
            db.save('Prueba','2026-12',data,0)
            january=recurring_for_month(db.rows(),'Prueba','2027-01')
            self.assertEqual(len(january),2)
            self.assertEqual(january[0]['cuota'],2)
            self.assertEqual(january,recurring_for_month(db.rows(),'Prueba','2027-01'))
            self.assertEqual(recurring_for_month(db.rows(),'Prueba','2027-02')[0]['cuota'],3)
            self.assertEqual(len(recurring_for_month(db.rows(),'Prueba','2027-03')),1)
            self.assertEqual(recurring_for_month(db.rows(),'Otra','2027-01'),[])
            stopped=stopped_discounts([d['id'] for d in january],[],january[:1])
            db.save('Prueba','2027-01',{'rate':5000,'days':new_days('2027-01'),'discounts':january[:1],'discount_stops':stopped},0)
            feb=recurring_for_month(db.rows(),'Prueba','2027-02')
            self.assertEqual(len(feb),1)
            self.assertEqual(feb[0]['cuota'],3)
            self.assertEqual(recurring_for_month(db.rows(),'Prueba','2027-03'),[])
            # A stale new month cannot revive a terminated series.
            with self.assertRaises(ValueError):
                db.save('Prueba','2027-02',{'rate':5000,'days':new_days('2027-02'),'discounts':[january[1]]},0)
            legacy_rows=db.rows()+[('Prueba','2027-02',{'discounts':[january[1]]},1,'')]
            self.assertEqual(recurring_for_month(legacy_rows,'Prueba','2027-03'),[])
            self.assertEqual(len(db.get('Prueba','2026-12')[0]['discounts']),3)
            self.assertEqual(len(db.get('Prueba','2027-01')[0]['discounts']),1)
            self.assertEqual(payment(db.get('Prueba','2026-12')[0])['descuentos_adicionales'],80000)
        with self.assertRaises(ValueError):
            normalize_discounts([{'tipo':'Préstamo','monto':10,'modalidad':'Cuotas','cuotas':0}])
    def test_merge_existing_month(self):
        loan=normalize_discounts([{'tipo':'Préstamo','detalle':'Crédito','monto':50000,'modalidad':'Cuotas','cuotas':3}])[0]
        scheduled=[{**loan,'cuota':2}]
        legacy=[{'tipo':'Anticipo','detalle':'','monto':20000}]
        merged,added,linked,conflicts=merge_month_discounts(legacy,[],scheduled)
        self.assertEqual(len(merged),2)
        self.assertEqual(merged[1]['cuota'],2)
        self.assertEqual(len(added),1)
        self.assertEqual(legacy,[{'tipo':'Anticipo','detalle':'','monto':20000}])
        again,added,linked,conflicts=merge_month_discounts(merged,[],scheduled)
        self.assertEqual(again,merged)
        self.assertEqual(added,[])
        self.assertEqual(merge_month_discounts([], [loan['id']],scheduled)[0],[])
        duplicate=[{'tipo':'Préstamo','detalle':'Crédito','monto':50000}]
        result,added,linked,conflicts=merge_month_discounts(duplicate,[],scheduled)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['cuota'],2)
        self.assertEqual(len(linked),1)
        self.assertEqual(normalize_discounts([{'tipo':'Préstamo','monto':50000,'modalidad':'Único','cuotas':3}])[0]['modalidad'],'Cuotas')
    def test_discount_page_preserves_attendance_and_worker(self):
        days=new_days('2026-12')
        days[0]['atraso']=30
        data={'rate':5000,'default_hours':8,'days':days,'custom':'preserve'}
        with tempfile.TemporaryDirectory() as tmp:
            db=Store(path=Path(tmp)/'test.sqlite3')
            db.save('Ana','2026-12',data,0)
            db.save('Otra','2026-12',data,0)
            before,v,_=db.get('Ana','2026-12')
            after=discount_update_payload(before,[{'tipo':'Préstamo','detalle':'Crédito','monto':50000,'modalidad':'Cuotas','cuotas':3}],[])
            db.save('Ana','2026-12',after,v)
            saved,_,_=db.get('Ana','2026-12')
            self.assertEqual(saved['days'],days)
            self.assertEqual(saved['rate'],5000)
            self.assertEqual(saved['custom'],'preserve')
            self.assertEqual(payment(saved)['descuentos_adicionales'],50000)
            self.assertEqual(payment(db.get('Otra','2026-12')[0])['descuentos_adicionales'],0)
            self.assertEqual(recurring_for_month(db.rows(),'Ana','2027-01')[0]['cuota'],2)
            self.assertEqual(recurring_for_month(db.rows(),'Otra','2027-01'),[])
            self.assertEqual(db.revisions('Ana','2026-12')[1][0]['discounts'],[])
    def test_delete_series_cascade(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Store(path=Path(tmp)/'test.sqlite3')
            loan={'tipo':'Préstamo','detalle':'Crédito','monto':50000,'modalidad':'Cuotas','cuotas':4}
            permanent={'tipo':'Otro','detalle':'Permanente','monto':10000,'modalidad':'Permanente'}
            original={'rate':5000,'days':new_days('2026-12'),'payment_mode':'Monto fijo mensual','fixed_amount':600000,'discounts':[loan,permanent]}
            db.save('Ana','2026-12',original,0)
            orig,v,_=db.get('Ana','2026-12')
            loan_id,perm_id=[d['id'] for d in orig['discounts']]
            for month in ('2027-01','2027-02'):
                future={**original,'days':new_days(month),'discounts':recurring_for_month(db.rows(),'Ana',month)+[{'tipo':'Anticipo','monto':20000}]}
                future['days'][4]['atraso']=0
                db.save('Ana',month,future,0)
            db.save('Otra','2027-01',{**original,'days':new_days('2027-01'),'discounts':orig['discounts']},0)
            before=db.get('Ana','2027-01')[0]
            corrected=discount_update_payload(orig,[orig['discounts'][1]],[loan_id])
            preview=discount_cascade_preview(db.rows(),'Ana','2026-12',[loan_id])
            self.assertEqual([d['period'] for d in preview],['2027-01','2027-02'])
            with self.assertRaises(ValueError):
                db.save('Ana','2026-12',corrected,v,cascade_preview=[])
            self.assertEqual(len(db.get('Ana','2026-12')[0]['discounts']),2)
            db.save('Ana','2026-12',corrected,v,cascade_preview=preview)
            for month in ('2027-01','2027-02'):
                saved,ver,_=db.get('Ana',month)
                self.assertEqual(ver,2)
                self.assertEqual(payment(saved)['pago_final'],570000)
                self.assertEqual([d['id'] for d in saved['discounts']],[perm_id,None])
                self.assertEqual(len(db.revisions('Ana',month)),2)
            self.assertEqual(db.get('Ana','2027-01')[0]['days'],before['days'])
            self.assertEqual(db.get('Otra','2027-01')[1],1)
            self.assertEqual(payment(db.revisions('Ana','2026-12')[1][0])['pago_final'],540000)
            self.assertEqual([d['id'] for d in recurring_for_month(db.rows(),'Ana','2027-03')],[perm_id])
            # The same cascade works for a permanent deduction.
            current,v,_=db.get('Ana','2026-12')
            removed=discount_update_payload(current,[],[loan_id,perm_id])
            db.save('Ana','2026-12',removed,v,cascade_preview=discount_cascade_preview(db.rows(),'Ana','2026-12',[loan_id,perm_id]))
            self.assertEqual(payment(db.get('Ana','2027-01')[0])['pago_final'],580000)
            self.assertEqual(recurring_for_month(db.rows(),'Ana','2027-03'),[])
    def test_fixed_monthly_payment(self):
        days=new_days('2026-12')
        days[0]['estado']='Falta'
        days[1]['atraso']=60
        data={'rate':5000,'days':days,'payment_mode':'Monto fijo mensual','fixed_amount':600000,'discounts':[{'tipo':'Préstamo','monto':50000},{'tipo':'Otro','detalle':'Descuento','monto':20000}]}
        result=payment(data)
        self.assertEqual(result['faltas'],1)
        self.assertEqual(result['horas_atraso'],1)
        self.assertEqual(result['descuento_faltas'],0)
        self.assertEqual(result['descuento_atrasos'],0)
        self.assertEqual(result['base'],600000)
        self.assertEqual(result['pago_final'],530000)
        self.assertIsNone(result['horas_pagadas'])
        next_month={'rate':5000,'days':new_days('2027-01'),**payment_settings(data)}
        self.assertEqual(payment(next_month)['pago_final'],600000)
        self.assertEqual(payment_settings(None),{'payment_mode':'Por hora','fixed_amount':0})
        self.assertEqual(payment({'rate':5000,'days':days})['pago_final'],875000)
        with tempfile.TemporaryDirectory() as tmp:
            db=Store(path=Path(tmp)/'test.sqlite3')
            db.save('Ana','2026-12',data,0)
            saved,v,_=db.get('Ana','2026-12')
            self.assertEqual(saved['payment_mode'],'Monto fijo mensual')
            self.assertEqual(saved['fixed_amount'],600000)
            db.save('Ana','2026-12',discount_update_payload(saved,[],[]),v)
            self.assertEqual(payment(db.get('Ana','2026-12')[0])['pago_final'],600000)
            self.assertEqual(payment(db.revisions('Ana','2026-12')[1][0])['pago_final'],530000)
        with self.assertRaises(ValueError):
            payment_settings({'payment_mode':'Monto fijo mensual','fixed_amount':0})
    def test_discount_and_history(self):
        days=new_days('2026-12')
        days[0]['atraso']=30
        data={'rate':5000,'days':days}
        gross=payment(data)['pago']
        with tempfile.TemporaryDirectory() as tmp:
            db=Store(path=Path(tmp)/'test.sqlite3')
            db.save('Prueba','2026-12',data,0)
            data['discounts']=[{'tipo':'Préstamo','detalle':'Cuota 1','monto':50000},{'tipo':'Anticipo','detalle':'','monto':20000}]
            db.save('Prueba','2026-12',data,1)
            saved,version,_=db.get('Prueba','2026-12')
            self.assertEqual(version,2)
            self.assertEqual(payment(saved)['pago_final'],gross-70000)
            self.assertEqual(payment(db.revisions('Prueba','2026-12')[1][0])['pago_final'],gross)
            self.assertEqual(payment({**data,'discounts':[{'tipo':'Otro','detalle':'Prueba','monto':100000000} ]})['pago_final'],0)
        with self.assertRaises(ValueError):
            normalize_discounts([{'tipo':'Otro','detalle':'','monto':100}])

if __name__=='__main__': unittest.main()
