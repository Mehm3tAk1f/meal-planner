import pytest

from mealplanner.models import UserProfile
from mealplanner.storage import PlanStore, export_json, import_json


@pytest.fixture
def store(tmp_path):
    return PlanStore(tmp_path / "plans.db")


def test_save_and_load(store, planner):
    plan = planner.plan(UserProfile(budget_eur=55))
    plan_id = store.save(plan)
    assert [p.id for p in store.all()] == [plan_id]
    assert store.load(plan_id) == plan
    assert plan.name


def test_rename_and_delete(store, planner):
    plan_id = store.save(planner.plan(UserProfile(budget_eur=55)))
    store.rename(plan_id, "Exam week")
    assert store.load(plan_id).name == "Exam week"
    store.delete(plan_id)
    assert store.all() == []
    with pytest.raises(KeyError):
        store.load(plan_id)


def test_export_then_import_gives_the_same_plan(planner):
    plan = planner.plan(UserProfile(budget_eur=55))
    assert import_json(export_json(plan)) == plan


@pytest.mark.parametrize("bad", ["not json", "[]", '{"schema_version": 99}', '{"schema_version": 1}'])
def test_import_rejects_other_files(bad):
    with pytest.raises(ValueError):
        import_json(bad)


def test_plans_survive_reopening_the_database(tmp_path, planner):
    path = tmp_path / "plans.db"
    plan_id = PlanStore(path).save(planner.plan(UserProfile(budget_eur=55)))
    assert PlanStore(path).load(plan_id).profile.budget_eur == 55
