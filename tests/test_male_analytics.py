from analysis.male_analytics import parse_tags, quantile, summarize_market, summarize_ranks, summarize_tags


def test_market_counts_unique_works_but_preserves_appearance_rows():
    works=[{"work_pk":1,"platform":"qidian","category":"玄幻","original_category":"玄幻"},
           {"work_pk":2,"platform":"qidian","category":"未分类","original_category":None}]
    appearances=[{"work_pk":1,"platform":"qidian","category":"玄幻"},
                 {"work_pk":1,"platform":"qidian","category":"玄幻"},
                 {"work_pk":2,"platform":"qidian","category":"未分类"}]
    rows=summarize_market(works,appearances)
    fantasy=next(r for r in rows if r['category']=='玄幻')
    assert fantasy['work_count']==1
    assert fantasy['appearance_count']==2
    assert fantasy['appearance_works']==1
    assert sum(r['work_count'] for r in rows)==2


def test_rank_statistics_use_appearance_samples_and_linear_quartiles():
    rows=[{"work_pk":1,"rank_position":"1"},{"work_pk":1,"rank_position":"2"},
          {"work_pk":2,"rank_position":"3"},{"work_pk":3,"rank_position":"4"}]
    result=summarize_ranks(rows)
    assert result['appearance_count']==4
    assert result['unique_works']==3
    assert result['median']==2.5
    assert result['p25']==1.75
    assert result['p75']==3.25
    assert quantile([7],.25)==7


def test_tags_deduplicate_within_work_and_empty_values_are_ignored():
    assert parse_tags('["系统","系统","都市"]')==['系统','都市']
    assert parse_tags('')==[]
    assert parse_tags('[]')==[]
    works=[{"work_pk":1,"original_tags":"[\"系统\",\"系统\",\"都市\",\"VIP\"]"},
           {"work_pk":2,"original_tags":"[\"系统\",\"历史\"]"},
           {"work_pk":3,"original_tags":"[]"},
           {"work_pk":4,"original_tags":None}]
    per_work,counts,pairs=summarize_tags(works)
    assert counts=={'系统':2,'都市':1,'历史':1,'VIP':1}
    assert pairs[('历史','系统')]==1
    assert pairs[tuple(sorted(('都市','系统')))]==1
    # Status labels are counted as raw labels and classified separately downstream.
    assert len(per_work[3])==len(per_work[4])==0


def test_multiple_board_appearances_do_not_multiply_tag_frequency():
    works=[{"work_pk":1,"original_tags":"[\"A\",\"B\"]"}]
    appearances=[{"work_pk":1},{"work_pk":1},{"work_pk":1}]
    _,counts,pairs=summarize_tags(works)
    market=summarize_market([{**works[0],"platform":"x","category":"未分类","original_category":""}],
        [{**a,"platform":"x","category":"未分类"} for a in appearances])
    assert counts=={'A':1,'B':1}
    assert pairs[('A','B')]==1
    assert market[0]['appearance_count']==3
    assert market[0]['appearance_works']==1


def test_same_category_is_kept_separate_by_platform_denominator():
    works=[{"work_pk":1,"platform":"qidian","category":"都市","original_category":"都市"},
           {"work_pk":2,"platform":"qimao","category":"都市","original_category":"都市"},
           {"work_pk":3,"platform":"qimao","category":"玄幻奇幻","original_category":"玄幻"}]
    rows=summarize_market(works,[])
    qidian=next(x for x in rows if x['platform']=='qidian')
    qimao=next(x for x in rows if x['platform']=='qimao' and x['category']=='都市')
    assert qidian['platform_denominator']==1 and qimao['platform_denominator']==2
    assert qidian['share']==1.0 and qimao['share']==0.5
    assert len([x for x in rows if x['category']=='都市'])==2
