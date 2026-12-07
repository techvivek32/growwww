"""Execution isolation during the observation period (the owner's safeguards, 3 Dec 2026). These are static checks of the
code itself, so a later edit that breaks isolation fails the test suite:
  - the research box's Groww client cannot place, modify or cancel an order;
  - the observation jobs (survey and snapshot, forward test, watchlists, news, incident log) never write the website
    executor's feed (livex_days / livex_events, read by livex.today_state) and never open a paper trade;
  - the alpha paper book can only be opened by hand, never by a scheduled job or the API;
  - the forward test's frozen rules and code are unchanged."""
import ast
from pathlib import Path

from mnha_research import daylists, forward, incidents

PKG = Path(__file__).resolve().parents[1] / "mnha_research"
DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
OBSERVERS = ("shadow", "forward", "daylists", "news", "incidents", "news_agent")
# livex functions the observers may call: all compute or read, none writes (checked below)
LIVEX_READ_ONLY = {"prepare_ctx", "nifty_first", "full_features", "regime_flags", "habits", "rstop_frac", "flip_decision",
                   "price_day", "load_models", "model_path"}
WRITES = ("INSERT", "UPDATE ", "DELETE", "write_text", "json.dump(", "to_parquet", "np.save", ".replace(", "open(")


def _tree(name: str) -> tuple[str, ast.Module]:
    src = (PKG / f"{name}.py").read_text()
    return src, ast.parse(src)


def _docstrings(tree: ast.Module) -> set[int]:
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                ids.add(id(first.value))
    return ids


def test_groww_client_cannot_place_orders():
    src, tree = _tree("groww")
    docs = _docstrings(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            assert "order" not in n.value.lower(), f"order endpoint in groww.py: {n.value!r}"
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("post", "put", "delete", "patch"):
            # the only non-GET request is the login token mint
            assert n.func.attr == "post" and "/v1/token/" in ast.get_source_segment(src, n), ast.get_source_segment(src, n)


def test_observation_jobs_never_write_the_executor_feed_or_open_trades():
    for name in OBSERVERS:
        src, tree = _tree(name)
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.level == 1:
                mods = [n.module] if n.module else [a.name for a in n.names]
                assert not {"livex_session", "active", "paper"} & set(mods), f"{name} imports {mods}"
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "livex":
                assert n.attr in LIVEX_READ_ONLY or n.attr.isupper(), f"{name} uses livex.{n.attr}"
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "manual":
                assert name == "daylists", f"{name} uses manual.{n.attr}"
        for w in ("livex_days", "livex_events"):
            assert w not in src or name == "incidents" and f"INSERT INTO {w}" not in src, f"{name} touches {w}"
    # the one paper-trade path among them (the morning picks) stays switched off
    assert daylists.PICKS_ON is False


def test_livex_functions_the_observers_call_do_not_write():
    src, tree = _tree("livex")
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    seen, todo = set(), set(LIVEX_READ_ONLY)
    while todo:
        f = todo.pop()
        if f in seen or f not in funcs:
            continue
        seen.add(f)
        todo |= {c.func.id for c in ast.walk(funcs[f]) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in funcs}
    assert LIVEX_READ_ONLY <= seen
    for f in seen:
        body = ast.get_source_segment(src, funcs[f])
        assert not [w for w in WRITES if w in body], f"livex.{f} writes: {[w for w in WRITES if w in body]}"


def test_alpha_paper_book_opens_only_by_hand():
    for p in PKG.glob("*.py"):
        if p.name in ("paper.py", "__main__.py"):
            continue
        assert "paper.start" not in p.read_text(), f"{p.name} can open a paper book"
    for unit in DEPLOY.glob("*.service"):
        assert "paper-start" not in unit.read_text(), f"{unit.name} opens a paper book"


def test_forward_test_stays_frozen():
    v = forward.version()
    assert v["rules"] == incidents.FROZEN["rules"] and v["code"] == incidents.FROZEN["code"]
    assert v["models"] in (incidents.FROZEN["models"], "missing")  # the model file lives only on the research box


def test_the_learner_never_writes_trading_state():
    src, tree = _tree("learn")
    for w in ("INSERT", "UPDATE ", "DELETE", "livex_events", "live-trading", "manual_trades", "paper_books"):
        assert w not in src, f"learn.py touches {w}"
    # its only output outside data/learn is the paper rule file the paper engine reads
    assert "livex.LEARN_FILE" in src and "today_state" not in src
