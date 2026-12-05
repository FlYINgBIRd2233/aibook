from __future__ import annotations
import json,sqlite3,hashlib
from pathlib import Path
from collections import Counter
from novelscope_paths import PROJECT_ROOT
ROOT=PROJECT_ROOT
MALE=''.join(map(chr,(0x7537,0x9891)))

def audit_db(path):
    c=sqlite3.connect(f'{Path(path).resolve().as_uri()}?mode=ro',uri=True);c.row_factory=sqlite3.Row
    c.execute('PRAGMA query_only=ON')
    works=c.execute('SELECT * FROM works WHERE gender=?',(MALE,)).fetchall()
    ranks=c.execute('SELECT COUNT(*) FROM rank_appearances r JOIN works w USING(work_pk) WHERE w.gender=?',(MALE,)).fetchone()[0]
    by={}; platform_terms={}; nonempty={};empty={}
    for p in ('fanqie','qidian','qimao'):
        rows=[r for r in works if r['platform']==p]; by[p]=len(rows); labels=set(); non=0; emp=0
        for r in rows:
            try: val=json.loads(r['original_tags'] or 'null')
            except (ValueError,TypeError): val=None
            if isinstance(val,list):
                if val: non+=1
                else: emp+=1
                labels.update(str(x).strip() for x in val if str(x).strip())
        platform_terms[p]=labels;nonempty[p]=non;empty[p]=emp
    # Resolve category from source identity fields as current analysis does.
    categories={p:set() for p in by}; mapped={p:set() for p in by}
    for w in works:
        cands=c.execute('SELECT normalized_json,classification_json FROM appearances WHERE platform=? ORDER BY appearance_id DESC',(w['platform'],)).fetchall()
        for a in cands:
            n=json.loads(a['normalized_json'] or '{}')
            sid=n.get('work_id') or n.get('platform_work_id') or n.get('book_id') or n.get('id')
            if str(sid or '')==str(w['platform_work_id']):
                cat=json.loads(a['classification_json'] or '{}').get('unified_category_l1')
                if cat:
                    categories[w['platform']].add(cat);mapped[w['platform']].add(w['work_pk']);break
        if w['work_pk'] not in mapped[w['platform']]: categories[w['platform']].add('未分类')
    work_sig=hashlib.sha256(json.dumps([tuple(r) for r in works],ensure_ascii=False,default=str,sort_keys=False).encode()).hexdigest()
    rankrows=c.execute('SELECT r.* FROM rank_appearances r JOIN works w USING(work_pk) WHERE w.gender=? ORDER BY r.rank_appearance_id',(MALE,)).fetchall()
    rank_sig=hashlib.sha256(json.dumps([tuple(r) for r in rankrows],ensure_ascii=False,default=str).encode()).hexdigest()
    male_ids={(r['platform'],str(r['platform_work_id'])) for r in works}
    male_apps=[]
    for a in c.execute('SELECT platform,normalized_json,classification_json FROM appearances ORDER BY appearance_id'):
        try: n=json.loads(a['normalized_json'] or '{}')
        except (ValueError,TypeError): n={}
        sid=n.get('work_id') or n.get('platform_work_id') or n.get('book_id') or n.get('id')
        if (a['platform'],str(sid or '')) in male_ids:
            male_apps.append((a['platform'],a['normalized_json'],a['classification_json']))
    app_sig=hashlib.sha256(json.dumps(male_apps,ensure_ascii=False).encode()).hexdigest()
    c.close()
    return {'works':len(works),'rank_appearances':ranks,'male_works_signature':work_sig,'male_ranks_signature':rank_sig,'male_appearances_signature':app_sig,'male_appearance_records':len(male_apps),'by_platform':by,'labels_union':len(set.union(*platform_terms.values())) if platform_terms else 0,
        'platform_label_pairs':sum(map(len,platform_terms.values())),'platform_labels':{p:len(x) for p,x in platform_terms.items()},
        'nonempty_tag_works':nonempty,'empty_tag_arrays':empty,'categories':{p:len(x) for p,x in categories.items()},
        'mapped':{p:len(x) for p,x in mapped.items()},'qidian_categories':sorted(categories.get('qidian',set()))}

def main():
    current=audit_db(ROOT/'data'/'classification.sqlite3')
    backups=sorted((ROOT/'data'/'backups').glob('classification_before_*.sqlite3'))
    prior=audit_db(backups[-1]) if backups else None
    changed=bool(prior and (prior['male_works_signature']!=current['male_works_signature'] or prior['male_ranks_signature']!=current['male_ranks_signature'] or prior['male_appearances_signature']!=current['male_appearances_signature']))
    report=f'''# MVP 统计口径对照与差异说明

## 逐项对照

| 指标 | 规划报告/先前说法 | 本次按数据库复算 | 差异原因 |
|---|---:|---:|---|
| 起点统一一级题材数 | 11 | {current['categories']['qidian']}（包含“未分类”） | 规划口径只统计已映射的一级题材；本次市场表把两部无分类证据作品显式列为“未分类”。去掉该桶后为 11。 |
| 原始标签值总数 | 140 | {current['labels_union']} 个跨平台原文去重值；{current['platform_label_pairs']} 个平台×标签组合 | 140 是各平台标签字面值数分别求和；同一标签跨平台重复出现会重复计入。全局不合并语义、但按原文字面去重为 {current['labels_union']}。 |
| 起点有标签作品数 | 782 | {current['by_platform']['qidian']} 部作品，其中 {current['nonempty_tag_works']['qidian']} 部有非空标签数组、{current['empty_tag_arrays']['qidian']} 部为空数组 | 784 是作品分母；782 是非空标签作品数。空 JSON 数组 `[]` 不算有标签，但作品保留在作品分母内。NULL/空白与空数组分别检查。 |

## 分母和过滤规则

- 作品分母：`works.gender='男频'`，按数据库主键 `(platform, platform_work_id)` 的唯一作品；当前总数 {current['works']}。
- 榜单出现：`rank_appearances` 每条记录计一次；重复作品跨榜出现不去重。当前总数 {current['rank_appearances']}。
- 标签值：每部作品 JSON 数组先去掉空项并对同作品重复标签去重；不排除状态词。状态词仍列在频次中，但必须标为状态信息，不能作为创作卖点。
- 未分类：市场分布明确作为一个一级分类桶计作品；“一级题材数”若用于已映射题材覆盖，应另报不含未分类的数目。
- 空标签：空数组、NULL、空白分别处理；空数组不产生标签、不计入“有标签作品数”，但不从作品总分母剔除。

## 数据库是否变化

当前数据库复算得到 {current['works']} 部男频作品和 {current['rank_appearances']} 条榜单出现。最近可用备份：`{backups[-1].relative_to(ROOT).as_posix() if backups else '无'}`。备份统计摘要：`{json.dumps(prior,ensure_ascii=False) if prior else '无备份'}`。

当前库与最近备份之间，男频作品行、男频榜单出现行及可按平台作品 ID 关联的原始/分类 appearance 行签名{'不同' if changed else '一致'}。因此{'存在' if changed else '未发现'}本分析涉及的男频数据变动；此前运行没有记录各自的数据库文件哈希，仍无法将差异定位到两次分析的精确时间区间。计数差异的直接原因仍由上表口径解释。建议后续记录数据库文件 SHA-256、采集时间和脚本版本。
'''
    out=ROOT/'reports'/'male_keyword_engine'/'analytics_scope_comparison.md'
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(report,encoding='utf-8')
    print(json.dumps({'current':current,'prior':prior,'prior_path':str(backups[-1]) if backups else None},ensure_ascii=False))

if __name__=='__main__':main()
