# Public project state

Life Is All You Need ships a local bilingual workbench. The Chinese and English README files cover setup, sample handoffs and how to contribute feedback. Each interview keeps its selected language across follow-up versions.

The repository includes the interviewer, Skill Maker, Benchmark Maker, source verification, long-interview paging, per-browser model settings, persistent handoff jobs, tests and synthetic examples.

Select an interview in the sidebar to delete that version. The dialog identifies the selected interview. After an interrupted request, the workbench checks the stored record before removing it from the list. A follow-up version keeps the regression material it needs when a parent is deleted.

The project name and the Home icon return to the homepage in the current interface language. The public distribution includes the original SVG logo in the header and browser tab. Selecting the logo also returns to the homepage. If the file is absent, the project name and Home icon remain available.

Run `python -m unittest discover -s tests -q` and each of the four JavaScript controller tests under `tests/` with Node.js.
