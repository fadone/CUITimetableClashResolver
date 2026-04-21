# CUI Timetable Clash Resolver App

This is a Streamlit version of the original PyQt timetable app.

## What it does

- Upload a timetable PDF and parse courses
- Or load timetable data from the portal
- Search available courses
- Select courses
- Auto-attach matching labs
- Build a clash-aware timetable
- Download the timetable as CSV

## Local run

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Notes

- The portal source depends on the remote site staying available and keeping the same HTML structure.
