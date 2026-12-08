import copy
import unittest

from easybench import agenda


def goal(name, state="open", sources=(), **kwargs):
    return dict(goal=name, status=state, sources=list(sources), **kwargs)


class AgendaTests(unittest.TestCase):
    def test_migrate_legacy_order_without_mutating_or_renumbering_known_ids(self):
        old = [goal("谁处理同名人员"), goal("怎样交表", id="G2"), goal("谁来批准")]
        saved = copy.deepcopy(old)
        rows = agenda.normalize(old)
        self.assertEqual([r["id"] for r in rows], ["G1","G2","G3"])
        self.assertEqual(agenda.normalize(rows), rows)
        self.assertEqual(old, saved)

    def test_extra_ids_accepted_by_old_releases_do_not_block_resume(self):
        old = [goal("旧模型自定义字段", id="sign-off"), goal("已有明确编号", id="G1"),
               goal("同号的另一个未决问题", id="G1"), goal("非文本扩展", id={"vendor": "x"})]
        saved = copy.deepcopy(old)
        upgraded = agenda.normalize(old)
        self.assertEqual([g["id"] for g in upgraded], ["G2", "G1", "G3", "G4"])
        self.assertEqual(agenda.normalize(upgraded), upgraded)
        self.assertEqual(old, saved)
        updated = agenda.merge(old, [goal("同号的另一个未决问题", "covered", ["A1"], id="G3")])
        self.assertEqual(updated[2]["status"], "covered")
        self.assertEqual(updated[1]["status"], "open")
        with self.assertRaises(ValueError):
            agenda.merge(old, [goal("本轮错误编号", id="sign-off")])
        with self.assertRaises(ValueError):
            agenda.merge(old, [goal("同号的另一个未决问题", id="G1")])

    def test_omission_preserves_old_exception_and_blocks_premature_completion(self):
        old = [goal("查签名"), goal("等回复时其余记录如何办理")]
        first = agenda.merge(old, [goal("查签名", "covered", ["A1"])])
        for i in range(2, 82):
            first = agenda.merge(first, [goal(f"核对新批次 {i}", "covered", [f"A{i}"])])
        self.assertEqual(first[1], goal("等回复时其余记录如何办理", id="G2"))
        with self.assertRaisesRegex(ValueError, "G2"):
            agenda.require_ready(first)
        completed = agenda.merge(first, [goal("等回复时其余记录如何办理", "covered", ["A82"], id="G2")])
        agenda.require_ready(completed)
        self.assertEqual(len(first), len(completed))

    def test_open_goal_can_be_refined_without_duplication(self):
        old = [goal("如何处理异常", id="G1"), goal("怎样交表", id="G2")]
        new = agenda.merge(old, [goal("手机号缺失时怎样回访", id="G1"), goal("何时发送")])
        self.assertEqual([r["id"] for r in new], ["G1","G2","G3"])
        self.assertEqual(new[0]["goal"],"手机号缺失时怎样回访")
        self.assertEqual(agenda.merge(new, []), new)

    def test_closed_id_cannot_be_recycled_and_reopen_requires_support(self):
        old = [goal("谁有发送权限", "covered", ["A3"], id="G1")]
        for updates in ([goal("检查交表日期", id="G1")], [goal("谁有发送权限", id="G1")],
                        [goal("新目标", id="G7")], [goal("新目标","unavailable")]):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                agenda.merge(old, updates)
        reopened = agenda.merge(old, [goal("谁有发送权限", sources=["A6"], id="G1")])
        self.assertEqual(reopened[0]["sources"], ["A6"])
        self.assertEqual(reopened[0]["status"], "open")

    def test_ambiguous_legacy_title_and_conflicting_updates_cannot_overwrite(self):
        old = [goal("清点人员"),goal("清点人员")]
        with self.assertRaisesRegex(ValueError,"相同目标"):
            agenda.merge(old,[goal("清点人员","covered",["A2"])])
        new = agenda.merge(old,[goal("清点人员","covered",["A2"],id="G2")])
        self.assertEqual(new[0]["status"],"open")
        self.assertEqual(new[1]["status"],"covered")
        with self.assertRaisesRegex(ValueError,"多次"):
            agenda.merge([], [goal("第一次交付"),goal("第一次交付")])
