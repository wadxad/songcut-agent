import unittest
from songcut_desktop.chat_report import report, render


class ReportTests(unittest.TestCase):
    def test_old_disagreement_keeps_the_original_record_and_reports_votes(self):
        raw=('第 38 首 · 区间 · 待识曲\n仅复核第 38 首，本次采样 5 处。\n'
             +''.join(f'02:2{i}:00  ·  《{name}》\n' for i,name in enumerate('甲乙甲甲甲'))
             +'不同位置命中了不同歌曲，切点未变。')
        summary=report(raw)
        self.assertIn('《甲》4 处、《乙》1 处',summary.markdown)
        self.assertIn('38重新识曲',summary.markdown)
        self.assertEqual(summary.sections[0][1],raw)

    def test_legacy_final_splits_and_alerts(self):
        original = ("候选 26 段，歌名待核 4 段。仍需试听 26 段。有 21 段存在插话线索。\n"
                    "精修首尾 3 段 · 拆分连唱 7 处\n"
                    "01:54:40.136 · 指纹服务异常\n"
                    "自动拆分 · 甲结束 00:02:00.010，乙开始 00:02:01.005。\n"
                    "待核歌名 · 第 6、7、9、25 段\n"
                    "已保存候选，可发“撤销调整”。")
        summary = report(original)
        for value in ('已核实 22', '06、07、09、25', '指纹服务异常', '01:54:40.136',
                      '疑似插话 21 段', '可能计费'):
            self.assertIn(value, summary.markdown)
        self.assertNotIn('精修首尾',summary.markdown)
        self.assertIn('1 处',summary.sections[0][0])
        self.assertIn('00:02:01.005',summary.sections[0][1])
        self.assertIn('拆分连唱 7 处',summary.sections[1][1])

    def test_no_invented_numbers(self):
        data = report('候选 3 段，歌名待核 1 段。本地检查后建议试听 2 段。')
        self.assertNotIn('**待核歌名**',data.markdown)
        self.assertIn('建议试听 2 段',data.markdown)
        self.assertEqual(len(data.sections),1)
        invalid = '候选 2 段，歌名待核 3 段。'
        self.assertEqual(report(invalid).markdown, invalid)

    def test_recheck_and_multi_step_outcome(self):
        reply = '复核了 3 段，2 段高把握，1 段仍待核。同步了 1 个单曲项目。\n仍待核的编号为 3。'
        self.assertIn('03', report(reply).markdown)
        self.assertEqual(report(reply).sections[0][1],reply)
        group = '仅复核第 2、4 首，更新了 1 个歌名。切点保持不变。\n后续步骤未执行。'
        self.assertIn('后续步骤未执行',report(group).markdown)

    def test_only_trusted_markup(self):
        output = render('## 标题\n- **强调** ' + chr(96) + '命令' + chr(96) +
                        '\n<img src="file:///local">\n![x](https://example.com)\n<a href="url">test</a>')
        self.assertNotIn('##',output)
        self.assertNotIn('**',output)
        self.assertIn('•',output)
        self.assertIn('命令',output)
        self.assertNotIn('<img',output)
        self.assertNotIn('<a ',output)
        self.assertIn('&lt;img',output)
