"""Tests for dev_notes.py: developer mode notes become TODO.md lines that point at the code."""
import tempfile
import unittest
from pathlib import Path

import dev_notes

PAGE = """<style>
#go{color:red}
</style>
<button class="primary" id="go">Generate</button>
<div id="out"></div>
<script>
async function generate(){
  const b=$('go');
  b.disabled=true;
}
$('go').onclick=generate;
$('out').addEventListener('click',e=>{
  const r=e.target.closest('[data-retry]');if(r)retry(r.dataset.retry);
});
</script>
"""


class DevNoteTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "index.html").write_text(PAGE, encoding="utf-8")
        self.files = [self.root / "index.html"]

    def tearDown(self):
        self.dir.cleanup()

    def test_refs_name_the_markup_and_the_functions_that_use_an_id(self):
        refs = dev_notes.code_refs({"ids": ["go", "app"]}, self.files, self.root)
        self.assertEqual(refs, ["index.html:4 (markup)", "index.html:8 (generate())", "index.html:11 ($('go').onclick)"])

    def test_css_lines_are_skipped(self):
        refs = dev_notes.code_refs({"ids": ["go"]}, self.files, self.root)
        self.assertNotIn("index.html:2", " ".join(refs))

    def test_data_attributes_find_delegated_handlers(self):
        refs = dev_notes.code_refs({"ids": [], "data": ["retry"]}, self.files, self.root)
        self.assertEqual(refs, ["index.html:13 ($('out') click listener)"])

    def test_an_ancestor_id_is_used_when_the_element_has_none(self):
        refs = dev_notes.code_refs({"ids": ["out"]}, self.files, self.root)
        self.assertEqual(refs[0], "index.html:5 (markup)")
        self.assertIn("index.html:12 ($('out') click listener)", refs)

    def test_unsafe_names_are_ignored(self):
        self.assertEqual(dev_notes.code_refs({"ids": [".*"], "classes": ["a b"]}, self.files, self.root), [])

    def test_note_line_is_one_line_with_element_page_and_code(self):
        line = dev_notes.note_line("Make this\nbigger", {"tag": "BUTTON", "id": "go", "classes": ["primary"], "label": "Generate",
                                                          "path": "#go", "handler": "#go.onclick = generate"},
                                   {"model": "gpt2 (GPT Image 2, WaveSpeed)", "mode": "", "open": "", "language": "en-US"},
                                   ["index.html:4 (markup)"])
        self.assertEqual(line, '- [ ] Dev note: Make this bigger — on `button#go.primary` "Generate"; CSS path `#go`; '
                               'handler `#go.onclick = generate`; page: model gpt2 (GPT Image 2, WaveSpeed), language en-US; '
                               'code: index.html:4 (markup).')
        self.assertNotIn("\n", line)

    def test_append_todo_adds_a_line_and_creates_the_file(self):
        todo = self.root / "TODO.md"
        dev_notes.append_todo(todo, "- [ ] one")
        todo.write_text(todo.read_text() + "- [ ] two", encoding="utf-8")  # no final newline
        dev_notes.append_todo(todo, "- [ ] three")
        self.assertEqual(todo.read_text(), "# To-do\n\n- [ ] one\n- [ ] two\n- [ ] three\n")


if __name__ == "__main__":
    unittest.main()
