"""Closed-set semantic mapping for author supplied opening tags."""
from __future__ import annotations
import json
from typing import Any, Callable

def build_messages(tags: list[dict], concepts: list[dict]) -> list[dict[str,str]]:
    allowed=[{k:c.get(k,'') for k in ('standard_concept_id','standard_concept_name','dimension','subcategory','applicability_rule','related_expressions_not_to_merge')} for c in concepts]
    system=("将网络小说简介开头的作者特色标签映射到给定Word标准概念。只允许使用候选ID；"
      "不同来源词库的同名概念不可合并；不得跨维度或创造概念。语义明确且只有一个合理概念时 status=confirmed；"
      "存在多个合理候选时 status=pending_review 并列出候选；无合适概念时 unmatched。"
      "逐字保留输入标签。返回严格JSON：{\"mappings\":[{\"tag\":\"\",\"status\":\"confirmed|pending_review|unmatched\",\"candidates\":[{\"standard_concept_id\":\"\",\"reason\":\"\"}]}]}。"
      "不得把题材惯例当作证据；短标签含义不清时返回unmatched或pending_review。")
    user=json.dumps({'author_tags':tags,'allowed_concepts':allowed},ensure_ascii=False,separators=(',',':'))
    return [{'role':'system','content':system},{'role':'user','content':user}]

def validate(payload: Any, tags: list[dict], concepts: list[dict], source_file: str) -> tuple[list[dict],list[dict]]:
    if isinstance(payload,str): payload=json.loads(payload)
    if not isinstance(payload,dict) or set(payload)!={'mappings'} or not isinstance(payload['mappings'],list): raise ValueError('invalid mapping JSON')
    allowed={c['standard_concept_id']:c for c in concepts}; input_tags={str(t['tag']) for t in tags}; accepted=[]; rejected=[]; seen=set()
    for row in payload['mappings']:
        if not isinstance(row,dict) or set(row)!={'tag','status','candidates'} or row['tag'] not in input_tags or row['tag'] in seen or row['status'] not in {'confirmed','pending_review','unmatched'} or not isinstance(row['candidates'],list):
            rejected.append({'row':row,'reason':'invalid tag/status/shape or duplicate'}); continue
        seen.add(row['tag']); valid=[]
        for item in row['candidates']:
            if not isinstance(item,dict) or set(item)!={'standard_concept_id','reason'}: continue
            c=allowed.get(item['standard_concept_id'])
            if c and isinstance(item['reason'],str) and item['reason'].strip(): valid.append({'standard_concept_id':c['standard_concept_id'],'standard_concept_name':c['standard_concept_name'],'dimension':c['dimension'],'reason':item['reason'][:500]})
        if row['status']=='confirmed' and len(valid)!=1: row_status='pending_review' if valid else 'unmatched'
        elif row['status']=='pending_review' and len(valid)<1: row_status='unmatched'
        elif row['status']=='unmatched': valid=[]; row_status='unmatched'
        else: row_status=row['status']
        accepted.append({'author_tag':row['tag'],'status':row_status,'candidates':valid,'source_dictionary':source_file,'mapping_method':'deepseek_closed_set','human_review_status':'pending'})
    for tag in input_tags-seen: accepted.append({'author_tag':tag,'status':'unmatched','candidates':[],'source_dictionary':source_file,'mapping_method':'deepseek_closed_set','human_review_status':'pending'})
    return accepted,rejected

def map_batch(tags:list[dict],concepts:list[dict],source_file:str,provider:Callable,cache:dict|None=None):
    cache=cache if cache is not None else {}; key=(source_file,tuple(sorted(t['tag'] for t in tags)))
    if key in cache: return cache[key],[]
    messages=build_messages(tags,concepts); raw=provider(messages)
    rows,rejected=validate(raw,tags,concepts,source_file); cache[key]=rows
    return rows,rejected
