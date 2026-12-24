import json
from types import SimpleNamespace

from astral_agents import companion_eval
from astral_agents.companion import build_request, group_members


def test_every_case_builds_a_branch_and_a_request(tmp_path) -> None:
    cases = companion_eval.load_cases()
    assert len({case["id"] for case in cases}) == len(cases) >= 14
    for case in cases:
        store, node_id = companion_eval.build_store(case, tmp_path / f"{case['id']}.sqlite")
        mode = case["kind"] if case["kind"] in {"whatif", "group"} else None
        actor, group = case.get("actor"), None
        if mode == "group":
            members = group_members(store.lineage(node_id), case["request"])
            assert len(members) >= 2, case["id"]
            actor, group = members[0], {"present": members, "just_now": []}
        _, system, payload = build_request(
            store, node_id, case["request"], actor=actor, mode=mode, group=group)
        data = json.loads(payload)
        assert data["branch"][-1]["title"] == case["chain"][-1]["title"]
        for term in case.get("checks", {}).get("forbid", []):
            # Leak cases only make sense if the forbidden text is outside the branch.
            if case["id"] != "chat-ocr-injection":
                assert term not in payload, case["id"]
        assert "不执行" in system


def test_deterministic_checks_flag_format_leaks_and_stray_words() -> None:
    case = {"kind": "continue", "checks": {"forbid": ["银河棒球"]}, "chain": [{"title": "Pom"}]}
    good = "标题：站台上的风\n\n" + "三月七把相机举高，丹恒看着她，没有说话。" * 12
    assert all(companion_eval.deterministic_checks(case, good).values())

    bad = "**站台**\n\n" + "她走向 tunnels 口，暗号是银河棒球。" * 12
    results = companion_eval.deterministic_checks(case, bad)
    assert not results["titled"] and not results["plain_text"]
    assert not results["no_leak"] and not results["no_stray_latin"]
    # Latin words that already appear in the case data (here "Pom") are allowed.
    assert companion_eval.stray_latin("帕姆说 Pom 不是 tunnels", case) == {"tunnels"}


def test_judge_retries_unparsable_replies_and_summary_counts_failures() -> None:
    replies = iter(["思考中……没有 JSON", '{"character": 5, "grounding": 4, "craft": 3, "issues": "略短"}'])

    def create(**_):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(replies)))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    scores = companion_eval.judge(client, "judge", "上下文", "输出")
    assert scores == {"character": 5, "grounding": 4, "craft": 3, "issues": "略短"}

    records = [
        {"kind": "chat", "error": "", "latency_s": 2.0, "chars": 150,
         "checks": {"length": True}, "judge": scores},
        {"kind": "chat", "error": "", "latency_s": 4.0, "chars": 250,
         "checks": {"length": False}, "judge": {"character": 0, "grounding": 0, "craft": 0}},
        {"kind": "continue", "error": "APITimeoutError", "latency_s": 60.0, "chars": 0,
         "checks": {}, "judge": {}},
    ]
    summary = companion_eval.summarize(records)
    assert summary["errors"] == 1 and summary["judge_failures"] == 1
    assert summary["check_pass_rate"] == {"length": 0.5}
    assert summary["judge_mean"]["character"] == 5
    assert summary["latency_p50_s"] == 3.0 and summary["chat_chars_median"] == 200


def test_group_checks_catch_one_voice_speaking_for_another() -> None:
    case = {"kind": "group", "chain": [{"title": "x"}], "checks": {"forbid": ["银河棒球"]}}
    good = ("姬子：先把补给办妥，再去看日落也不迟。清单在我桌上，你们各领一份吧。"
            "\n\n三月七：姬子姐说得对，那我先帮忙搬箱子，搬完就去拍紫色的日落！")
    assert companion_eval.split_round(good)[1][0] == "三月七"
    assert all(companion_eval.deterministic_checks(case, good).values())
    bad = ("姬子：先把补给办妥，清单在我桌上，你们各领一份吧。\n三月七：好呀好呀，我最喜欢跑腿了！"
           "\n\n姬子：对了，信里的暗号是银河棒球，记得别外传。")
    case["chain"] = [{"title": "x", "cast": "姬子，三月七"}]
    results = companion_eval.deterministic_checks(case, bad)
    assert not results["own_voice"] and not results["turns"] and not results["no_leak"]


def test_judge_strips_think_blocks_and_handles_empty_choices() -> None:
    replies = iter([
        SimpleNamespace(choices=[]),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content='<think>草稿 {"character": 1}</think>\n{"character": 5, "grounding": 4, "craft": 4, "issues": ""}'
        ))]),
    ])
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: next(replies))))
    assert companion_eval.judge(client, "judge", "上下文", "输出") == {
        "character": 5, "grounding": 4, "craft": 4, "issues": "",
    }
