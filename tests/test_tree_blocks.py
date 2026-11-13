"""Folder trees vs drawn box-and-arrow diagrams in plain fenced blocks (decision 64)."""

from owler import blocks

TREE = """```
app/
├── api/
│   ├── routes.py
│   └── auth.py
└── core/
    └── engine.py
```
"""

BOXES = """```
┌──────────────┐      ┌─────────────┐
│   Gateway    │ ───► │   Worker    │
└──────┬───────┘      └─────────────┘
       │
       ├── retries
       └── metrics
```
"""

FLOW = """```
[Hourly Schedule]
    │
    ▼
Extract step
    │
    └── writes raw files
Load step
    │
    └── merges into tables
Report step
```
"""


def test_a_folder_tree_is_parsed():
    got = {(f.subject, f.object) for f in blocks.facts(TREE)}
    assert got == {("api", "app"), ("routes.py", "api"), ("auth.py", "api"), ("core", "app"), ("engine.py", "core")}


def test_a_drawn_box_diagram_is_not_a_tree_and_stays_visible_to_the_extractor():
    assert blocks.facts(BOXES) == []
    assert blocks.hide(BOXES) == BOXES


def test_a_flow_sketch_with_a_few_branch_marks_is_not_a_tree():
    assert blocks.facts(FLOW) == []


def test_tree_entries_never_carry_drawing_characters():
    t = "```\nroot/\n├── a ───►\n└── b\n```\n"
    assert {(f.subject, f.object) for f in blocks.facts(t)} == {("b", "root")}
