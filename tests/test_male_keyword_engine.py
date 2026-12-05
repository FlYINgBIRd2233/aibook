from analysis.male_keyword_engine import applicable, literal_match, match_description


def test_literal_match_preserves_span_and_context_and_honors_exclusion():
    assert literal_match('主角获得系统，拒绝系统奖励。','系统',['拒绝']) == []
    hits=literal_match('主角开启系统，世界随之改变。','系统',['拒绝'])
    assert len(hits)==1 and hits[0][0:2]==(4,6)
    assert '主角开启系统' in hits[0][2]


def test_scope_filter_and_candidate_is_not_human_confirmation():
    entries=[{'concept_id':'c1','standard_concept':'修仙','synonym_expressions':'修真；仙侠','applicable_category':'玄幻奇幻', 'exclusion_rule':''}]
    assert applicable(entries[0],'玄幻奇幻')
    assert not applicable(entries[0],'都市')
    matches=match_description('主角踏上修真之路。',entries,'玄幻奇幻')
    assert len(matches)==1
    assert matches[0]['matched_phrase']=='修真'
    assert matches[0]['result_type']=='词面候选（非人工确认）'
    assert matches[0]['human_status']=='待人工审核'
