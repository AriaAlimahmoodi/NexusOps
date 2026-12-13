from dataclasses import replace

import pytest

from tests.test_phase3_analytical_access import Client, read, term
from tools.analytical_access import ReadBudget
from tools.computational_engine.service import read_skill_metric
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET


def fixture():
    return Client({MARKET: [
        {"data_classification":"synthetic","skills":["python","python"],"job_field":"software"},
        {"data_classification":"synthetic","skills":["sql"],"job_field":"software"},
        {"data_classification":"synthetic","skills":[],"job_field":"software"},
        {"data_classification":"synthetic","skills":["python"],"job_field":"network"},
        {"data_classification":"real","skills":["python"],"job_field":"software"},
    ]})


@pytest.mark.parametrize("metric,expected,denominator", [
    ("demand_count",1,None), ("demand_share",100/3,3), ("recorded_share",50,2),
    ("posting_frequency",1,None),
])
def test_retained_metrics_reuse_exact_facet_read(metric,expected,denominator):
    client=fixture()
    budget=ReadBudget()
    result=read_skill_metric(read(client),metric,"پایتون",filters=(term("job_field","software"),),budget=budget)
    assert result["status"]=="computed" and result["result"]==pytest.approx(expected)
    assert result["numerator"]==1 and result["denominator"]==denominator
    assert result["evidence"].classification=="synthetic" and result["evidence"].complete
    assert result["population_documents"]==3 and result["recorded_documents"]==2
    assert len(client.calls)==budget.requests==1


def test_empty_population_does_not_make_up_percentage():
    client=fixture()
    result=read_skill_metric(read(client),"demand_share","python",filters=(term("job_field","missing"),))
    assert result["status"]=="not_computable" and result["result"] is None
    assert result["denominator"]==0
    count=read_skill_metric(read(client),"demand_count","python",filters=(term("job_field","missing"),))
    assert count["status"]=="computed" and count["result"]==0


@pytest.mark.parametrize("filters", [(term("skills","python"),),(term("person_id","protected"),)])
def test_unapproved_population_filter_does_not_read(filters):
    client=fixture()
    with pytest.raises(ValueError):
        read_skill_metric(read(client),"demand_share","python",filters=filters)
    assert not client.calls


def test_unconnected_metric_does_not_read():
    client=fixture()
    with pytest.raises(ValueError):
        read_skill_metric(read(client),"peak_year","python")
    assert not client.calls


def test_inconsistent_read_cannot_become_computation():
    actual=read(fixture())
    class InvalidAccess:
        def execute(self,request,*,budget=None):
            result=actual.execute(request,budget=budget)
            return replace(result,data={"total_documents":1,"counts":{"matching":2,"recorded":1}})
    result=read_skill_metric(InvalidAccess(),"recorded_share","python")
    assert result["status"]=="unavailable" and result["result"] is None
