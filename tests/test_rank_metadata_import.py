from __future__ import annotations
import csv, io, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from webapp import classification_data as cd

DAY="\u65e5\u699c"; WEEK="\u5468\u699c"; MONTH="\u6708\u699c"
class ImportMetadataFixTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix="novelscope-metadata-v2-"); self.db_path=Path(self.temp.name)/"isolated.sqlite3"; self.patch=patch.object(cd,"DB_PATH",self.db_path); self.patch.start()
 def tearDown(self): self.patch.stop(); self.temp.cleanup()
 @staticmethod
 def payload(platform,work_id,channel,scope,rank_name,period_code,category="\u90fd\u5e02 / \u90fd\u5e02\u9ad8\u6b66",rank_type="\u5927\u70ed\u699c"):
  f=io.StringIO(newline=""); w=csv.writer(f)
  w.writerow(["platform_code","channel","rank_scope","rank_name","rank_type","rank_period","collected_at","rank_position","platform_work_id","title","author","original_category","tags","description"])
  w.writerow([platform,channel,scope,rank_name,rank_type,"2026-10","2026-11-08 22:37:00","1",work_id,"title-"+work_id,"author",category,"[]","description"])
  return f.getvalue().encode("utf-8-sig")
 @staticmethod
 def metadata(platform,name,business,scope,channel,category,period,code):
  return {"platform":platform,"rank_name":name,"rank_category":business,"rank_scope":scope,"channel":channel,
          "platform_category":category,"period_type":period,"period_code":code,"period_code_confirmed":True}
 def test_seven_required_scope_channel_period_scenarios_write_consistently(self):
  cases=[
   ("qimao","\u4e03\u732b\u7537\u9891\u5927\u70ed\u65e5\u699c","non_new_book","total","male","\u4e0d\u9002\u7528",DAY,"2026-11-08","male"),
   ("qimao","\u4e03\u732b\u7537\u9891\u5927\u70ed\u6708\u699c","non_new_book","total","male","\u4e0d\u9002\u7528",MONTH,"2026-11","male"),
   ("qimao","\u4e03\u732b\u5973\u9891\u5927\u70ed\u65e5\u699c","non_new_book","total","female","\u4e0d\u9002\u7528",DAY,"2026-11-08","female"),
   ("qimao","\u4e03\u732b\u5973\u9891\u65b0\u4e66\u6708\u699c","new_book","total","female","\u4e0d\u9002\u7528",MONTH,"2026-11","female"),
   ("qimao","\u4e03\u732b\u7537\u9891\u5386\u53f2\u5206\u7c7b\u699c","non_new_book","category","male","\u5386\u53f2",WEEK,"2026-W45","male"),
   ("qimao","\u4e03\u732b\u5973\u9891\u73b0\u4ee3\u8a00\u60c5\u5206\u7c7b\u699c","non_new_book","category","female","\u73b0\u4ee3\u8a00\u60c5",MONTH,"2026-11","female"),
   ("qimao","\u5168\u7ad9\u6df7\u5408\u603b\u699c","non_new_book","total","all","\u4e0d\u9002\u7528",WEEK,"2026-W45","all"),
  ]
  expected=[]
  for i,(platform,name,business,scope,channel,pcat,period,code,csvchannel) in enumerate(cases):
   data=self.payload(platform,str(i+1),csvchannel,scope,name,code)
   suggestion=cd.preview_file(f"case-{i}.csv",data,platform)["metadata_suggestion"]
   self.assertEqual(suggestion["channel"],csvchannel)
   meta=self.metadata(platform,name,business,scope,channel,pcat,period,code)
   cd.import_confirmed(f"case-{i}.csv",data,platform,meta); expected.append((business,scope,channel,pcat,period,code))
  db=sqlite3.connect(self.db_path); db.row_factory=sqlite3.Row
  rows=db.execute("SELECT rank_category,rank_scope,channel,platform_category,period_type,period_code FROM rank_appearances ORDER BY rank_appearance_id").fetchall()
  self.assertEqual([tuple(r) for r in rows],expected)
  for i in range(len(cases)):
   imported=json.loads(db.execute("SELECT rank_metadata_json FROM imports WHERE file_name=?",(f"case-{i}.csv",)).fetchone()[0])
   batch=json.loads(db.execute("SELECT rank_metadata_json FROM import_batches WHERE file_name=?",(f"case-{i}.csv",)).fetchone()[0])
   self.assertEqual((imported["rank_scope"],imported["channel"],imported["period_type"],imported["period_code"]),expected[i][1:3]+expected[i][4:6])
   self.assertEqual(batch["channel"],expected[i][2])
  db.close()
  api=cd.rank_records({"rank_scope":"total","channel":"male"},page_size=10)
  self.assertEqual(len(api["items"]),2)
  self.assertTrue(all(x["rank_scope"]=="total" and x["channel"]=="male" for x in api["items"]))
 def test_channel_conflict_requires_explicit_human_confirmation(self):
  data=self.payload("qimao","conflict","male","total","\u4e03\u732b\u7537\u9891\u5927\u70ed\u65e5\u699c","2026-11-08")
  meta=self.metadata("qimao","\u4e03\u732b\u5973\u9891\u5927\u70ed\u65e5\u699c","non_new_book","total","female","\u4e0d\u9002\u7528",DAY,"2026-11-08")
  with self.assertRaisesRegex(ValueError,"CSV channel conflicts"):
   cd.import_confirmed("conflict.csv",data,"qimao",meta)
  result=cd.import_confirmed("conflict-confirmed.csv",data,"qimao",{**meta,"channel_override_confirmed":True})
  db=sqlite3.connect(self.db_path); self.assertEqual(db.execute("SELECT channel FROM rank_appearances").fetchone()[0],"female"); db.close()
  self.assertFalse(result["duplicate_file"])
 def test_work_gender_is_not_mistaken_for_rank_channel_and_no_filename_inference(self):
  data=b"platform_code,gender,rank_name,rank_type,original_category,platform_work_id,title,author,rank_position\nqimao,female,\xe4\xb8\x83\xe7\x8c\xab\xe5\xa4\xa7\xe7\x83\xad\xe6\x8e\x92\xe8\xa1\x8c\xe6\xa6\x9c,\xe7\x83\xad\xe6\x96\xb0\xe6\x8e\x92\xe8\xa1\x8c,\xe5\x8e\x86\xe5\x8f\xb2,99,title,author,1\n"
  p=cd.preview_file("male_filename.csv",data,"qimao")
  self.assertEqual(p["metadata_suggestion"]["channel"],"")
  self.assertNotIn("channel",p["metadata_suggestion"]["conflicts"][0] if p["metadata_suggestion"]["conflicts"] else {})
 def test_preview_blocks_missing_title_and_reports_field_quality_before_import(self):
  data=self.payload("qimao","missing-title","male","total","榜单","2026-11-08").decode("utf-8-sig").replace("title-missing-title,author",",author").encode("utf-8-sig")
  preview=cd.preview_file("missing-title.csv",data,"qimao")
  self.assertEqual(preview["blocking_record_count"],1)
  self.assertEqual(preview["importable_record_count"],0)
  self.assertEqual(preview["quality_check"]["title_missing_count"],1)
  self.assertGreaterEqual(preview["quality_check"]["author_missing_count"],0)
  self.assertGreaterEqual(preview["warning_record_count"],1)
 def test_qimao_snapshot_periods_override_api_month_and_period_formats_validate(self):
  rows=[{"rank_name":"\u4e03\u732b\u7537\u9891\u5927\u70ed\u699c","rank_period":"2026-10","collected_at":"2026-11-08 12:00"}]
  day=cd.resolve_rank_period("qimao","non_new_book",rows,DAY); month=cd.resolve_rank_period("qimao","non_new_book",rows,MONTH)
  self.assertEqual((day["period_code"],day["period_code_source"]),("2026-11-08","collected_at_snapshot"))
  self.assertEqual((month["period_code"],month["period_code_source"]),("2026-11","collected_at_snapshot"))
  base=self.metadata("qimao","x","non_new_book","total","male","\u4e0d\u9002\u7528",DAY,"2026-11")
  with self.assertRaises(ValueError): cd.validate_rank_metadata(base,"qimao",rows)
  with self.assertRaises(ValueError): cd.validate_rank_metadata({**base,"period_type":MONTH,"period_code":"2026-11-08"},"qimao",rows)
  week={**base,"period_type":WEEK,"period_code":"2026-W45"}
  self.assertEqual(cd.validate_rank_metadata(week,"qimao",rows)["period_code"],"2026-W45")
  with self.assertRaises(ValueError): cd.validate_rank_metadata({**week,"period_code":"2026-W99"},"qimao",rows)
if __name__=="__main__": unittest.main()
