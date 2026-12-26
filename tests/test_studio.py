import base64,io,unittest
from azs_learning import collection,workbook
from openpyxl import load_workbook
from azs_migrate import load_migrations
from azs_achievements import day_streaks
from datetime import date

class Studio(unittest.TestCase):
    def test_idle(self):
        self.assertEqual(collection([]),[False]*4)
    def test_preview(self):
        self.assertEqual(collection([dict(correct=3,section_id='preview')]),[True]*3+[False])
    def test_topic(self):
        self.assertEqual(collection([dict(correct=6,section_id='abc',subject='Жан Пиаже')]),[False,True,False,False])
    def test_gap(self):
        d=day_streaks([date(2025,1,1)]*2,date(2025,1,5))
        self.assertEqual((d['active_days'],d['current_day_streak']),(1,0))
    def test_excel(self):
        data=workbook(dict(learners=[],trend=[],topics=[],tasks=[dict(login='a',task='=1+1',done_at=None)]))
        b=load_workbook(io.BytesIO(base64.b64decode(data['file'])))
        self.assertEqual(b['Задания']['B2'].data_type,'s')
        self.assertEqual(len(b.sheetnames),4)
    def test_queue(self):
        for hours in (24,72,168,336,720):
            self.assertIn(str(hours)+' hours',load_migrations()[-1].sql)
