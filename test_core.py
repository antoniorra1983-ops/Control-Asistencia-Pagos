import unittest, tempfile
from pathlib import Path
from core import new_days, payment, normalize_discounts, Store

class TestPayroll(unittest.TestCase):
    def test_calendar(self):
        d={x['fecha']:x for x in new_days('2026-12')}
        self.assertEqual(d['2026-12-08']['estado'],'Descanso')
        self.assertEqual(d['2026-12-25']['estado'],'Descanso')
        self.assertEqual(d['2026-12-05']['estado'],'Descanso')
        self.assertEqual(d['2026-12-07']['estado'],'Trabajado')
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
