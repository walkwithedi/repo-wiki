"""Unit tests for scripts/sources.py: packages of source files that come with converted text."""
import csv
import hashlib
import io
import json
import os
import zipfile

from test_scripts import Tmp, read, run, write

EN = ["No.", "File in the zip", "Markdown file", "Document in it", "Source path", "Code", "Reason", "Pictures",
      "Last modified", "Size (bytes)", "SHA-256", "Note"]
ZH = ["序号", "包内文件", "对应md", "md内文档", "原始路径", "原因代码", "收集原因", "图片数", "文档最后修改",
      "大小（字节）", "SHA-256", "说明"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def package(path, files, extra=(), zh=False, top="", listed=True):
    """files: [(source path, bytes, reason code, pictures)]"""
    folder, name = ("原文件/", "清单.csv") if zh else ("sources/", "list.csv")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(ZH if zh else EN)
    with zipfile.ZipFile(path, "w") as z:
        for i, (rel, data, code, pics) in enumerate(files, 1):
            z.writestr(top + folder + rel, data)
            w.writerow([i, folder + rel, "" if code == "format" else "docs.md", os.path.splitext(rel)[0], rel, code,
                        "why", pics, "", len(data), sha(data), ""])
        if listed:
            z.writestr(top + name, "\ufeff" + buf.getvalue())
        for n, data in extra:
            z.writestr(top + n, data)


class SourcesTest(Tmp):
    def setUp(self):
        super().setUp()
        self.lib, self.work = self.p("lib"), self.p("work")
        write(self.p("lib", "_kb.json"), json.dumps({"schema": 1, "language": "en", "timezone": "+00:00",
                                                     "convert": {"enabled": True, "image_limit": 5}}))
        self.index = []

    def entry(self, name, body, src="", digest=""):
        write(self.p("lib", name), body)
        self.index.append("%s | %s%s" % (name, src or name, " | " + digest if digest else ""))
        write(self.p("lib", "01_File-Index.md"), "# Index\n\n" + "\n".join(self.index) + "\n")

    def open(self, *packages):
        return run("sources.py", "open", *packages, "--work", self.work).stdout

    def match(self, *args):
        return run("sources.py", "match", "--work", self.work, "--library", self.lib, *args).stdout

    def add(self, out="out", check=True):
        return run("sources.py", "add", "--work", self.work, "--library", self.lib, "--out", self.p(out), check=check)

    def test_open_lists_text_chat_and_files(self):
        package(self.p("p.zip"), [("a/plan.pptx", b"one", "pictures", 2), ("notes.md", b"# x", "attachment", 0)],
                extra=[("文档/docs.md", "# text"), ("文档/docs_图片清单.md", "# list"), ("聊天记录/chat_record.csv", "a,b\n1,2\n")], zh=True, top="pack/")
        out = self.open(self.p("p.zip"))
        self.assertEqual([x for x in out.splitlines() if x.startswith("md:")],
                         ["md: " + os.path.join(self.work, "sources", "p", "pack", "文档", "docs.md")])
        self.assertIn("chat tables: ", out)
        self.assertIn("picture list: ", out)
        self.assertIn("source files: 2", out)

    def test_open_refuses_names_outside(self):
        for name in ("../out.txt", "/abs.txt"):
            with zipfile.ZipFile(self.p("bad.zip"), "w") as z:
                z.writestr(name, "x")
            p = run("sources.py", "open", self.p("bad.zip"), "--work", self.work, check=False)
            self.assertEqual(p.returncode, 1)
            self.assertIn("not a usable package", p.stdout)
        self.assertFalse(os.path.exists(self.p("work", "out.txt")))
        self.assertFalse(os.path.exists(self.p("work", "sources", "out.txt")))

    def test_same_file_in_two_packages_once(self):
        package(self.p("a.zip"), [("plan.pptx", b"one", "pictures", 1)])
        package(self.p("b.zip"), [("plan.pptx", b"one", "pictures", 1), ("x.pdf", b"two", "scan", 0)])
        self.assertIn("source files: 2", self.open(self.p("a.zip"), self.p("b.zip")))

    def test_match_by_hash_path_and_name(self):
        package(self.p("p.zip"), [("h.pptx", b"one", "pictures", 1), ("a/p.docx", b"two", "drawing", 0),
                                  ("n.docx", b"three", "pictures", 1), ("mail.eml", b"four", "pictures", 1),
                                  ("new.msg", b"five", "format", 0)])
        self.entry("02_A_Plan_by-hash.md", "# by hash\n", "other.pptx", sha(b"one")[:16])
        self.entry("02_A_Plan_by-path.md", '---\nSource path: "a/p.docx"\n---\n\n# p\n', "p.docx")
        self.entry("02_A_Plan_by-name.md", "# n\n", "n.docx")
        self.entry("02_A_Mail_one.md", "# 1\n", "mail.eml")
        self.entry("02_A_Mail_two.md", "# 2\n", "mail.eml")
        self.open(self.p("p.zip"))
        out = self.match().splitlines()
        self.assertTrue(out[0].startswith("add\t1 02_A_Plan_by-hash.md <- h.pptx") and "| by hash |" in out[0], out)
        self.assertTrue(out[1].startswith("add\t2 02_A_Plan_by-path.md <- a/p.docx") and "| by path |" in out[1], out)
        self.assertTrue(out[2].startswith("add\t3 02_A_Plan_by-name.md <- n.docx") and "| by name |" in out[2], out)
        self.assertTrue(out[3].startswith("ambiguous\t4 mail.eml"), out)
        self.assertTrue(out[4].startswith("unmatched\t5 new.msg"), out)
        self.assertIn("3 to add, 0 done, 1 ambiguous, 1 unmatched | pictures: 2 in 3 files, limit 5: read", out[5])
        self.assertTrue(self.match("--image-limit", "1").strip().endswith("limit 1: ask"))

    def test_add_only_adds_and_is_marked(self):
        package(self.p("p.zip"), [("a/one.docx", b"one", "pictures", 1), ("a/two.docx", b"two", "pictures", 1)])
        body = ("---\nTopic: x\n---\n\n# one\n\n> Source path: a/one.docx\n> Extracted: 2026-01-02\n\nText one.\n\n---\n\n"
                "# two\n\n> Source path: a/two.docx\n\nText two.\n")
        self.entry("02_A_Plan_both.md", body)
        self.open(self.p("p.zip"))
        self.assertIn("2 to add", self.match())
        write(self.p("work", "add_1.md"), "[Picture: page 1] Login page.\n")
        write(self.p("work", "add_2.md"), "[Picture: page 2] A -> B\n")
        self.add()
        new = read(self.p("out", "02_A_Plan_both.md"))
        self.assertLess(new.index("Text one."), new.index("Login page."))
        self.assertLess(new.index("Login page."), new.index("# two"))
        self.assertLess(new.index("Text two."), new.index("A -> B"))
        self.assertEqual(new.count("### Pictures and drawings of the source file"), 2)
        rest = iter(new.split("\n"))
        self.assertTrue(all(any(x == y for y in rest) for x in body.split("\n")), "nothing of the entry is lost")
        self.assertEqual(read(self.p("lib", "02_A_Plan_both.md")), body, "the library itself is untouched")
        # delivered: the next run finds both done
        write(self.p("lib", "02_A_Plan_both.md"), new)
        self.assertIn("0 to add, 2 done", self.match())
        p = self.add("again", check=False)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(os.listdir(self.p("again")), [])

    def test_unmatched_text_is_not_written(self):
        package(self.p("p.zip"), [("x.docx", b"one", "pictures", 1)])
        self.entry("02_A_Plan_other.md", "# other\n")
        self.open(self.p("p.zip"))
        self.match()
        write(self.p("work", "add_1.md"), "text")
        p = self.add(check=False)
        self.assertEqual(p.returncode, 1)
        self.assertIn("skipped: add_1.md (unmatched)", p.stdout)

    def test_delivery_of_an_added_entry(self):
        """package.py takes the changed entry alone, without a new index row."""
        package(self.p("p.zip"), [("a/one.docx", b"one", "pictures", 1)])
        self.entry("02_A_Plan_one.md", "# one\n\n> Source path: a/one.docx\n\nText.\n", "one.docx")
        self.open(self.p("p.zip"))
        self.match()
        write(self.p("work", "add_1.md"), "[Picture: page 1] Login page.\n")
        self.add()
        run("package.py", "preview", self.p("out"), "--library", self.lib, "--plan", self.p("work", "plan.json"),
            "--in-place", "--run", self.p("work", "run.json"), "--confirmed")
        self.assertIn("Login page.", read(self.p("lib", "02_A_Plan_one.md")))

    def test_links(self):
        ns = ('xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
              'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"')

        def sp(i, text):
            return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="Box %d"/></p:nvSpPr><p:txBody><a:p><a:r><a:t>%s</a:t></a:r>'
                    '</a:p></p:txBody></p:sp>' % (i, i, text))
        cxn = ('<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="9" name="c"/><p:cNvCxnSpPr><a:stCxn id="2" idx="0"/>'
               '<a:endCxn id="3" idx="0"/></p:cNvCxnSpPr></p:nvCxnSpPr><p:spPr><a:ln><a:%s type="triangle"/></a:ln>'
               '</p:spPr></p:cxnSp>')
        with zipfile.ZipFile(self.p("d.pptx"), "w") as z:
            z.writestr("ppt/slides/slide1.xml", "<p:sld %s>%s%s%s</p:sld>" % (ns, sp(2, "Apply"), sp(3, "Approve"),
                                                                             cxn % "tailEnd"))
            z.writestr("ppt/slides/slide2.xml", "<p:sld %s>%s%s%s</p:sld>" % (ns, sp(2, "Apply"), sp(3, "Approve"),
                                                                             cxn % "headEnd"))
        out = run("sources.py", "links", self.p("d.pptx")).stdout
        self.assertIn("shape: Apply", out)
        self.assertIn("link: Apply -> Approve", out)
        self.assertIn("link: Apply <- Approve", out)


if __name__ == "__main__":
    import unittest
    unittest.main()
