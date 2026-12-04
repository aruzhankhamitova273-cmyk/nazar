
import streamlit as st


def render_zone_grid(zone_values):
    """3x3 демонстрациялық аймақ картасы."""

    st.subheader("🗺️ 3×3 аймақтық карта")
    st.caption("Синтетикалық демонстрациялық индекс")

    for r, row in enumerate(zone_values):
        columns = st.columns(3, gap="large")

        for index, value in enumerate(row):
            if value < 15:
                color, bg, level = "#1D5FB4", "", "Төмен · шартты индекс"
            elif value < 25:
                color, bg, level = "#B7791F", "", "Орташа · шартты индекс"
            else:
                color, bg, level = "#B4452A", "", "Жоғары · шартты индекс"

            with columns[index]:
                st.markdown(
                    f'<div class="q-zone" style="--zc:{color};--zbg:{bg}">'
                    f'<div class="q-zone-title">Аймақ {r * 3 + index + 1}</div>'
                    f'<div class="q-zone-value">{value}</div>'
                    f'<div class="q-zone-bar"><span style="width:{min(100, value / 40 * 100):.0f}%"></span></div>'
                    f'<span class="q-zone-level">{level}</span></div>',
                    unsafe_allow_html=True,
                )


def render_zone_chart(values):
    """Демонстрациялық график пен қорытынды."""

    st.subheader("📊 Аймақтар бойынша индекстер")

    chart_data = {
        "Аймақ": [
            f"{i + 1}-аймақ"
            for i in range(len(values))
        ],
        "Индекс": values
    }

    st.bar_chart(
        chart_data,
        x="Аймақ",
        y="Индекс",
        color="#1D5FB4",
        height=400
    )

    st.caption(
        "График синтетикалық демонстрациялық деректерді көрсетеді."
    )

    if not values:
        st.info("Көрсетуге деректер жоқ.")
        return

    maximum = max(values)
    minimum = min(values)

    max_zone = values.index(maximum) + 1
    min_zone = values.index(minimum) + 1

    st.divider()
    st.subheader("📌 Қысқаша қорытынды")

    col1, col2 = st.columns(2)

    with col1:
        st.metric("Ең жоғары шартты индекс", maximum)
        st.caption(f"{max_zone}-аймақ")

    with col2:
        st.metric("Ең төмен шартты индекс", minimum)
        st.caption(f"{min_zone}-аймақ")


def render_demo_kpi(stats):
    """Демонстрациялық KPI көрсеткіштері."""

    st.subheader("📍 Демонстрациялық KPI")

    columns = st.columns(4)

    items = [
        ("Аймақ саны", stats["count"]),
        ("Орташа индекс", stats["average"]),
        ("Максималды индекс", stats["maximum"]),
        ("Минималды индекс", stats["minimum"])
    ]

    for column, (label, value) in zip(columns, items):
        with column:
            with st.container(border=True):
                st.metric(label, value)

    st.caption(
        "Барлық көрсеткіштер интерфейсті көрсетуге арналған "
        "синтетикалық деректер."
    )
