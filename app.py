import os
import re
import tempfile
from io import BytesIO

import bs4
import camelot
import pandas as pd
import requests
import streamlit as st
from pypdf import PdfReader

st.set_page_config(page_title="CUI Timetable Clash Resolver", layout="wide")

DEPARTMENTS = ["CS", "EE", "CE", "ME", "MS"]

DAYS = {
    "Monday": "Mon",
    "Tuesday": "Tue",
    "Wednesday": "Wed",
    "Thursday": "Thu",
    "Friday": "Fri",
    "Saturday": "Sat",
    "Sunday": "Sun",
    "Mon": "Mon",
    "Tue": "Tue",
    "Wed": "Wed",
    "Thu": "Thu",
    "Fri": "Fri",
    "Sat": "Sat",
    "Sun": "Sun",
}

SLOTS = ["1st Slot", "2nd Slot", "3rd Slot", "4th Slot", "5th Slot"]
TIMETABLE_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
DAY_ORDER = {day: i for i, day in enumerate(TIMETABLE_DAYS)}


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def canonicalize_day(day_value: str) -> str:
    day = normalize_text(day_value).replace(".", "")
    if not day:
        return day

    aliases = {
        "Monday": "Mon", "Mon": "Mon", "Mo": "Mon", "M": "Mon",
        "Tuesday": "Tue", "Tue": "Tue", "Tu": "Tue", "Tues": "Tue", "T": "Tue",
        "Wednesday": "Wed", "Wed": "Wed", "We": "Wed", "W": "Wed",
        "Thursday": "Thu", "Thu": "Thu", "Th": "Thu",
        "Friday": "Fri", "Fri": "Fri", "Fr": "Fri", "F": "Fri",
        "Saturday": "Sat", "Sat": "Sat", "Sa": "Sat",
        "Sunday": "Sun", "Sun": "Sun", "Su": "Sun",
    }

    titled = day.title()
    if titled in aliases:
        return aliases[titled]

    mapped = DAYS.get(titled, titled)
    short = mapped[:3].title()
    return aliases.get(short, mapped)


def canonicalize_slot(slot_value: str) -> str:
    slot = normalize_text(slot_value)

    slot_aliases = {
        "1": "1st Slot",
        "2": "2nd Slot",
        "3": "3rd Slot",
        "4": "4th Slot",
        "5": "5th Slot",
        "1st": "1st Slot",
        "2nd": "2nd Slot",
        "3rd": "3rd Slot",
        "4th": "4th Slot",
        "5th": "5th Slot",
        "1st Slot": "1st Slot",
        "2nd Slot": "2nd Slot",
        "3rd Slot": "3rd Slot",
        "4th Slot": "4th Slot",
        "5th Slot": "5th Slot",
        "Slot 1": "1st Slot",
        "Slot 2": "2nd Slot",
        "Slot 3": "3rd Slot",
        "Slot 4": "4th Slot",
        "Slot 5": "5th Slot",
    }

    if slot in slot_aliases:
        return slot_aliases[slot]

    match = re.search(r"(\d+)", slot)
    if match:
        n = int(match.group(1))
        if 1 <= n <= 5:
            return SLOTS[n - 1]

    return slot


def extract_class_name(reader: PdfReader, page_index: int) -> str:
    text = reader.pages[page_index].extract_text() or ""
    lines = [normalize_text(line) for line in text.split("\n") if normalize_text(line)]
    if not lines:
        return f"Page-{page_index + 1}"
    return lines[-1]


def process_pdf_bytes(pdf_bytes: bytes, progress_bar=None) -> pd.DataFrame:
    courses = []

    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        tmp.write(pdf_bytes)
        tmp_path = tmp.name

    try:
        reader = PdfReader(BytesIO(pdf_bytes))
        total_pages = len(reader.pages)

        for page_index in range(total_pages):
            tables = camelot.read_pdf(tmp_path, copy_text=["h"], pages=str(page_index + 1))
            if tables.n == 0:
                continue

            class_name = extract_class_name(reader, page_index)
            tab = tables[0].df
            if tab.empty or len(tab.columns) < 2:
                continue

            slots = tab.iloc[0]

            for _, row in tab.iloc[1:].iterrows():
                day = normalize_text(row.iloc[0])
                slot_no = 0
                for course in row.iloc[1:]:
                    slot_no += 1
                    cell = normalize_text(course)
                    if not cell:
                        continue

                    try:
                        raw_slot = normalize_text(str(slots.iloc[slot_no]).split("\n")[0])
                        slot = canonicalize_slot(raw_slot)
                    except Exception:
                        slot = SLOTS[slot_no - 1] if slot_no - 1 < len(SLOTS) else f"Slot {slot_no}"

                    attrs = [normalize_text(x) for x in str(course).split("\n") if normalize_text(x)]
                    if len(attrs) < 3:
                        continue

                    room = attrs[0]
                    subject = normalize_text(" ".join(attrs[1:-1]))
                    teacher = attrs[-1]
                    courses.append((class_name, day, slot, room, subject, teacher))

            if progress_bar is not None and total_pages:
                progress_bar.progress((page_index + 1) / total_pages)

        courses_df = pd.DataFrame(courses, columns=["class", "day", "slot", "room", "course", "teacher"])
        if not courses_df.empty:
            courses_df = courses_df.sort_values(["class", "course", "teacher", "day", "slot"]).reset_index(drop=True)
        return courses_df
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def process_timetable_from_datafurnish(selected_departments=None) -> pd.DataFrame:
    if selected_departments is None:
        selected_departments = ["BSE", "BCS", "BEE"]

    url = "https://portal.cuiwah.edu.pk/"
    url2 = "https://portal.cuiwah.edu.pk/DataFurnish3.php?page=1000"
    session = requests.Session()
    session.get(url, timeout=20)
    session.get(
        "https://portal.cuiwah.edu.pk/dfGeneral.php?rid=560127792&view=TableSimple&page=1000",
        timeout=20,
    )
    response = session.get(url2, timeout=20)
    response.raise_for_status()

    soup = bs4.BeautifulSoup(response.content, "html.parser")
    trs = soup.find_all("tr")
    data = []

    for tr in trs[6:-1]:
        tds = tr.find_all("td")
        row = [td.text.strip() for td in tds]
        if len(row) < 11:
            continue

        if row[0] not in selected_departments:
            continue

        class_name = f"{row[0]}-{row[1]}{row[2]}"
        day = canonicalize_day(row[4])

        try:
            slot = canonicalize_slot(str(row[9]))
        except Exception:
            continue

        room = row[6]
        course = row[3]
        teacher = row[7]
        class_type = row[10]
        if class_type == "Lab":
            course += " (Lab)"

        data.append((class_name, day, slot, room, course, teacher))

    df = pd.DataFrame(data, columns=["class", "day", "slot", "room", "course", "teacher"])
    if not df.empty:
        df = df.sort_values(["class", "course", "teacher", "day", "slot"]).reset_index(drop=True)
    return df


def split_courses(courses: pd.DataFrame):
    if courses.empty:
        empty = pd.DataFrame(columns=["class", "course", "teacher"])
        return empty.copy(), empty.copy()

    labs = (
        courses[courses["course"].str.contains("Lab", na=False)]
        .drop_duplicates(["class", "course", "teacher"])
        [["class", "course", "teacher"]]
        .reset_index(drop=True)
    )

    reg_courses = (
        courses[~courses["course"].str.contains("Lab", na=False)]
        .drop_duplicates(["class", "course", "teacher"])
        [["class", "course", "teacher"]]
        .reset_index(drop=True)
    )
    return reg_courses, labs


def match_lab(course: str, lab: str) -> bool:
    course_parts = [c for c in normalize_text(course).split(" ") if c]
    lab_parts = [l for l in normalize_text(lab).replace(".", "").replace(" (Lab)", "").split(" ") if l]

    if not lab_parts:
        return False

    matched = 0
    for lab_part in lab_parts:
        for course_part in course_parts:
            if lab_part in course_part:
                matched += 1
                break
    return matched == len(lab_parts)


def build_norm_key_parts(class_name: str, course_name: str, teacher_name: str) -> str:
    return " || ".join([
        normalize_text(class_name).casefold(),
        normalize_text(course_name).casefold(),
        normalize_text(teacher_name).casefold(),
    ])


def build_norm_key_from_row(row: pd.Series) -> str:
    return build_norm_key_parts(row["class"], row["course"], row["teacher"])


def process_courses_from_timetable(selected_courses: pd.DataFrame, all_courses: pd.DataFrame, labs: pd.DataFrame) -> pd.DataFrame:
    selected = selected_courses.copy().reset_index(drop=True)
    additions = []

    for _, course in selected.iterrows():
        class_labs = labs.loc[labs["class"] == course["class"]]
        for _, lab in class_labs.iterrows():
            if match_lab(course["course"], lab["course"]):
                additions.append(lab.to_dict())

    if additions:
        additions_df = pd.DataFrame(additions)
        selected = pd.concat([selected, additions_df], ignore_index=True)

    selected = selected.drop_duplicates(["class", "course", "teacher"])

    all_courses_norm = all_courses.copy()
    selected_norm = selected.copy()
    all_courses_norm["_norm_key"] = all_courses_norm.apply(build_norm_key_from_row, axis=1)
    selected_norm["_norm_key"] = selected_norm.apply(build_norm_key_from_row, axis=1)

    merged = all_courses_norm[all_courses_norm["_norm_key"].isin(selected_norm["_norm_key"])]
    merged = merged.drop(columns=["_norm_key"]).reset_index(drop=True)
    return merged


def slot_sort_key(slot_value: str):
    slot = canonicalize_slot(slot_value)
    if slot in SLOTS:
        return (0, SLOTS.index(slot))
    match = re.search(r"(\d+)", slot)
    if match:
        return (1, int(match.group(1)), slot.casefold())
    return (2, slot.casefold())


def day_sort_key(day_value: str):
    day = canonicalize_day(day_value)
    return (0, DAY_ORDER[day]) if day in DAY_ORDER else (1, day.casefold())


def ordered_unique(values, preferred_order):
    normalized = [normalize_text(v) for v in values if normalize_text(v)]
    seen = set()
    unique_values = []
    for value in normalized:
        if value not in seen:
            seen.add(value)
            unique_values.append(value)

    preferred = [value for value in preferred_order if value in seen]
    extras = [value for value in unique_values if value not in preferred]
    return preferred + extras


def create_timetable(courses: pd.DataFrame) -> pd.DataFrame:
    timetable = pd.DataFrame("", columns=SLOTS, index=TIMETABLE_DAYS)

    if courses.empty:
        return timetable

    for _, row in courses.iterrows():
        day = canonicalize_day(row["day"])
        slot = canonicalize_slot(row["slot"])

        if day not in TIMETABLE_DAYS:
            continue

        if slot not in timetable.columns:
            timetable[slot] = ""

        room = normalize_text(row["room"])
        course = normalize_text(row["course"])
        teacher = normalize_text(row["teacher"])
        new_value = f"{room}\n{course}\n{teacher}"

        existing = timetable.at[day, slot]
        if existing == "":
            timetable.at[day, slot] = new_value
        else:
            timetable.at[day, slot] = f"{existing}\n------CLASH------\n{new_value}"

    ordered_slots = [s for s in SLOTS if s in timetable.columns] + [
        s for s in sorted(timetable.columns, key=slot_sort_key) if s not in SLOTS
    ]

    timetable = timetable.reindex(index=TIMETABLE_DAYS, columns=ordered_slots)
    return timetable


def filter_courses(df: pd.DataFrame, query: str) -> pd.DataFrame:
    if df.empty or not query:
        return df

    q = query.strip().lower()
    mask = (
        df["class"].str.lower().str.contains(q, na=False)
        | df["course"].str.lower().str.contains(q, na=False)
        | df["teacher"].str.lower().str.contains(q, na=False)
    )
    return df[mask].reset_index(drop=True)


def make_key(row: pd.Series) -> str:
    return build_norm_key_parts(row["class"], row["course"], row["teacher"])


st.title("CUI Timetable Clash Resolver ")
st.caption("Upload a timetable PDF or load portal data, select courses, and build a timetable in the browser.")

if "all_courses" not in st.session_state:
    st.session_state.all_courses = pd.DataFrame(columns=["class", "day", "slot", "room", "course", "teacher"])
if "selected_keys" not in st.session_state:
    st.session_state.selected_keys = []
if "remove_keys" not in st.session_state:
    st.session_state.remove_keys = []
if "source_label" not in st.session_state:
    st.session_state.source_label = ""
if "course_editor" not in st.session_state:
    st.session_state.course_editor = pd.DataFrame()

with st.sidebar:
    st.header("Load data")
    load_mode = st.radio("Source", ["Upload PDF", "Portal data"], index=0)

    if load_mode == "Upload PDF":
        uploaded_file = st.file_uploader("Upload PDF", type=["pdf"])
        if st.button("Process PDF", use_container_width=True, disabled=uploaded_file is None):
            try:
                progress = st.progress(0.0)
                courses_df = process_pdf_bytes(uploaded_file.getvalue(), progress_bar=progress)
                progress.empty()
                st.session_state.all_courses = courses_df
                st.session_state.selected_keys = []
                st.session_state.remove_keys = []
                st.session_state.source_label = f"PDF: {uploaded_file.name}"
                st.session_state.course_editor = pd.DataFrame()
                st.session_state.pop("timetable", None)
                st.session_state.pop("final_courses", None)
                st.success(f"Loaded {len(courses_df)} timetable rows from PDF.")
            except Exception as exc:
                st.error(f"Could not process PDF: {exc}")
    else:
        dept_map = {
            "CS": "BCS",
            "EE": "BEE",
            "CE": "BCE",
            "ME": "BME",
            "MS": "BMS",
        }
        selected_depts = st.multiselect("Departments", DEPARTMENTS, default=["CS", "EE"])
        translated = [dept_map[d] for d in selected_depts if d in dept_map]

        if st.button("Load portal data", use_container_width=True):
            try:
                courses_df = process_timetable_from_datafurnish(selected_departments=translated or ["BCS", "BEE"])
                st.session_state.all_courses = courses_df
                st.session_state.selected_keys = []
                st.session_state.remove_keys = []
                st.session_state.source_label = "Portal data"
                st.session_state.course_editor = pd.DataFrame()
                st.session_state.pop("timetable", None)
                st.session_state.pop("final_courses", None)
                st.success(f"Loaded {len(courses_df)} timetable rows from portal.")
            except Exception as exc:
                st.error(f"Could not load portal data: {exc}")

all_courses = st.session_state.all_courses
reg_courses, labs = split_courses(all_courses)

left, right = st.columns([1.2, 1])

with left:
    st.subheader("Available courses")
    if st.session_state.source_label:
        st.write(f"Source: **{st.session_state.source_label}**")

    search_text = st.text_input("Search by class, course, or teacher")
    filtered = filter_courses(reg_courses, search_text)

    if filtered.empty:
        st.info("No courses loaded yet." if all_courses.empty else "No matching courses found.")
    else:
        filtered = filtered.copy()
        filtered["selected"] = False
        filtered["key"] = filtered.apply(make_key, axis=1)
        filtered.loc[filtered["key"].isin(st.session_state.selected_keys), "selected"] = True

        editor_df = filtered[["selected", "class", "course", "teacher", "key"]]

        edited_df = st.data_editor(
            editor_df,
            hide_index=True,
            use_container_width=True,
            disabled=["class", "course", "teacher", "key"],
            column_config={
                "selected": st.column_config.CheckboxColumn("Select"),
                "class": "Class",
                "course": "Course",
                "teacher": "Teacher",
                "key": None,
            },
            key="available_courses_editor",
        )

        if st.button("Add checked courses"):
            keys_to_add = edited_df.loc[edited_df["selected"], "key"].tolist()
            combined = list(dict.fromkeys(st.session_state.selected_keys + keys_to_add))
            st.session_state.selected_keys = combined
            st.success(f"Added {len(keys_to_add)} course(s). Total selected: {len(st.session_state.selected_keys)}.")
            st.rerun()

with right:
    st.subheader("Selected courses")
    if st.session_state.selected_keys:
        selected_rows = []
        key_to_row = {}
        reg_with_keys = reg_courses.copy()
        if not reg_with_keys.empty:
            reg_with_keys["key"] = reg_with_keys.apply(make_key, axis=1)
            key_to_row = reg_with_keys.set_index("key")[["class", "course", "teacher"]].to_dict("index")

        for key in st.session_state.selected_keys:
            row = key_to_row.get(key)
            if row:
                selected_rows.append({**row, "key": key})

        selected_df = pd.DataFrame(selected_rows).drop_duplicates()
        selected_editor_df = selected_df.copy()
        selected_editor_df["remove"] = False
        selected_editor_df = selected_editor_df[["remove", "class", "course", "teacher", "key"]]

        edited_selected_df = st.data_editor(
            selected_editor_df,
            hide_index=True,
            use_container_width=True,
            disabled=["class", "course", "teacher", "key"],
            column_config={
                "remove": st.column_config.CheckboxColumn("Remove"),
                "class": "Class",
                "course": "Course",
                "teacher": "Teacher",
                "key": None,
            },
            key="selected_courses_editor",
        )

        c1, c2 = st.columns(2)
        with c1:
            if st.button("Remove checked courses"):
                keys_to_remove = edited_selected_df.loc[edited_selected_df["remove"], "key"].tolist()
                st.session_state.selected_keys = [k for k in st.session_state.selected_keys if k not in keys_to_remove]
                st.success("Selected courses updated.")
                st.rerun()
        with c2:
            if st.button("Clear all"):
                st.session_state.selected_keys = []
                st.success("Cleared selected courses.")
                st.rerun()

        selected_df = selected_df[["class", "course", "teacher"]]
    else:
        selected_df = pd.DataFrame(columns=["class", "course", "teacher"])
        st.info("No courses selected yet.")

st.divider()
st.subheader("Generated timetable")

build_disabled = all_courses.empty or selected_df.empty
if st.button("Build timetable", disabled=build_disabled):
    final_courses = process_courses_from_timetable(selected_df, all_courses, labs)
    timetable = create_timetable(final_courses)
    st.session_state.final_courses = final_courses
    st.session_state.timetable = timetable

if "timetable" in st.session_state:
    timetable = st.session_state.timetable
    final_courses = st.session_state.get("final_courses", pd.DataFrame())

    st.caption(f"Selected timetable rows found: {len(final_courses)}")

    def highlight_clash(value):
        base = (
            "white-space: pre-wrap !important; "
            "color: white !important; "
            "background-color: #1f2937 !important;"
        )
        if isinstance(value, str) and "CLASH" in value:
            return (
                "white-space: pre-wrap !important; "
                "color: white !important; "
                "background-color: #b91c1c !important;"
            )
        return base

    styled_timetable = (
        timetable.style
        .map(highlight_clash)
        .set_properties(**{
            "white-space": "pre-wrap",
            "text-align": "left",
            "vertical-align": "top",
            "color": "white",
            "background-color": "#1f2937",
        })
        .set_table_styles([
            {"selector": "td", "props": [
                ("padding", "10px"),
                ("line-height", "1.35"),
                ("color", "white"),
                ("background-color", "#1f2937"),
                ("border", "1px solid #374151"),
            ]},
            {"selector": "th", "props": [
                ("text-align", "center"),
                ("color", "white"),
                ("background-color", "#111827"),
                ("border", "1px solid #374151"),
                ("padding", "10px"),
            ]},
            {"selector": "table", "props": [
                ("border-collapse", "collapse"),
                ("width", "100%"),
            ]},
        ])
    )

    st.markdown(
        styled_timetable.to_html(),
        unsafe_allow_html=True,
    )

    csv_1 = timetable.to_csv().encode("utf-8")
    st.download_button("Download timetable CSV", csv_1, file_name="timetable.csv", mime="text/csv")

    if not final_courses.empty:
        with st.expander("Show selected timetable rows"):
            st.dataframe(final_courses, use_container_width=True, hide_index=True)
    else:
        st.warning("No matching timetable rows were found for the selected courses. This usually means the extracted class/course/teacher values did not line up exactly, or the slot labels in the source data were unusual.")