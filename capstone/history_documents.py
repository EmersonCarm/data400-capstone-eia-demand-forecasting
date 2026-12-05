"""Editable report text and print-ready PDF drafts for the historical case study."""

from functools import partial
from pathlib import Path
from xml.sax.saxutils import escape


_SOURCES = [
    ("EIA-861M monthly electricity sales and revenue", "https://www.eia.gov/electricity/data/eia861m/"),
    ("BLS CPI-U data", "https://www.bls.gov/cpi/data.htm"),
    ("BLS explanation of the October 2025 CPI gap", "https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm"),
    ("Dominion Energy, 29 September 2026, historical demand chart, page 3", "https://www.pjm.com/-/media/DotCom/committees-groups/subcommittees/las/2026/20260929/20260929-item-5ai---dominion_energy.pdf"),
    ("PJM 2026 load forecast accuracy workbook", "https://www.pjm.com/-/media/DotCom/planning/res-adeq/load-forecast/2026-accuracy-report.xlsx"),
    ("EIA-861 annual utility data", "https://www.eia.gov/electricity/data/eia861/"),
    ("Virginia JLARC, Data Centers in Virginia, 2024", "https://jlarc.virginia.gov/landing-2024-data-centers-in-virginia.asp"),
    ("NOAA historical daily weather data", "https://www.ncei.noaa.gov/support/access-data-service-api-user-documentation"),
    ("EIA Henry Hub monthly natural gas prices", "https://www.eia.gov/dnav/ng/hist/rngwhhdm.htm"),
]


def _historical_sections(summary, test_report):
    s = summary
    scores = test_report["models"]
    ridge = scores["ridge"]["overall"]["mae_cents_per_kwh"]
    seasonal = scores["seasonal_naive"]["overall"]["mae_cents_per_kwh"]
    improvement = 100 * (1 - ridge / seasonal)
    return [
        ("Background", [
            "Virginia's JLARC study identifies data-center growth as an electricity-planning issue and discusses potential future costs for other customers [7]. This motivates a focused comparison of residential prices, electricity use and documented demand growth.",
            "Our residential population is EIA utility 19876 in Virginia. The study contains 108 utility-state-month observations from January 2017 through December 2025 [1]. Data-center and PJM provider demand are shown as separate retrospective context because their coverage is not verified to match the Virginia residential population [4,5]."]),
        ("Methods and source checks", [
            "Annual nominal prices equal 100 times summed residential revenue in thousands of dollars divided by summed electricity sales in MWh. Each month's revenue is deflated by CPI-U to 2017 dollars before calculating the annual real price. A full-year real price is reported only when all twelve CPI months are present [1,2].",
            "Electricity use per customer-month equals annual sales in kWh divided by the sum of monthly customer counts. These counts measure customer-month exposure rather than unique annual households. Annual use per average customer is also exported in the table.",
            f"The annual EIA-861 records provide a separate sensitivity check [6]. Nominal price growth is {s['reported_annual_price_change_pct']:.1f}% using those annual-source records, compared with {s['nominal_price_change_pct']:.1f}% using monthly-source totals. The largest absolute revenue difference is {s['maximum_revenue_source_difference_pct']:.2f}%, in {s['maximum_revenue_source_difference_year']}. The separate 2017 monthly-minus-annual revenue difference is {s['year_2017_revenue_difference_pct']:+.2f}%. Both source versions are retained; the cause is unverified."]),
        ("Historical residential findings", [
            f"Nominal annual average price increased from {s['first_nominal_price']:.2f} cents/kWh in {s['study_start']} to {s['last_nominal_price']:.2f} in {s['study_end']}, a change of {s['nominal_price_change_pct']:+.1f}% using monthly-source totals.",
            f"The last complete annual CPI comparison ends in {s['real_comparison_end']}. Real price changed from {s['first_real_price']:.2f} to {s['last_real_price']:.2f} cents/kWh in 2017 dollars between {s['real_comparison_start']} and {s['real_comparison_end']} ({s['real_price_change_pct']:+.1f}%). The nominal and real headline changes therefore cover different endpoints.",
            "October 2025 CPI is missing following the federal shutdown [3]. The 2025 real annual price is left unavailable, with 11/12 CPI months recorded. No October value is interpolated and no partial-year result is labeled a full annual price.",
            f"Average monthly electricity use per customer changed from {s['first_monthly_use_kwh']:,.0f} to {s['last_monthly_use_kwh']:,.0f} kWh between {s['study_start']} and {s['study_end']} ({s['usage_change_pct']:+.1f}%). This aggregate average does not establish that each household changed its consumption by the same amount."]),
        ("Data-center and provider-demand context", [
            f"Within the residential study's calendar, Dominion's service-territory data-center billing demand increased from {s['data_center_billing_first_mw']:,.0f} MW in {s['data_center_start_year']} to {s['data_center_billing_last_mw']:,.0f} MW in {s['data_center_end_year']} ({s['data_center_billing_change_pct']:+.1f}%) [4]. The source also reports a distinct coincident-demand series from 2020. The 2026F forecast is excluded from the historical figures.",
            f"A separate PJM provider series reports historical July peaks of {s['pjm_peak_first_mw']:,.0f} MW in {s['pjm_start_year']} and {s['pjm_peak_last_mw']:,.0f} MW in {s['pjm_end_year']} [5]. Billing demand, coincident demand and the PJM July-peak measure retain their original definitions and are not added together.",
            "Nominal residential prices and reported data-center demand both increased over the overlapping years, while residential use per customer-month was slightly lower at the endpoint. This is a descriptive comparison of separate populations. Inflation-adjusted price declines through 2024 do not establish that data centers had no price effect: no counterfactual or causal attribution is estimated."]),
        ("Household expenditure scenarios", [
            "At fixed usage, monthly expenditure change in dollars equals monthly kWh times the specified change in cents/kWh divided by 100. At 1,000 kWh, changes of +0.5, +1 and +2 cents/kWh correspond to +$5, +$10 and +$20 per month.",
            "The exported table includes 500, 1,000 and 1,500 kWh usage levels and both a price decrease and specified price increases. Annual changes assume twelve identical months. These are illustrative arithmetic scenarios, not estimated data-center effects, individual tariffs or complete household bills. Fixed charges, taxes and usage responses are excluded."]),
        ("Forecasting results for the final report", [
            f"The separate frozen Ridge model uses released price history and CPI inflation. On the same 24 test months in 2024-2025, its MAE is {ridge:.3f} cents/kWh, compared with {seasonal:.3f} for the same-month-last-year baseline and {scores['last_released']['overall']['mae_cents_per_kwh']:.3f} for the latest-released-price baseline. Ridge's average test error is {improvement:.1f}% lower than seasonal naive.",
            "This is a historical backtest using revised source values and assumed reporting delays of three months for electricity and one month for controls. Data-center demand is not a predictor in the selected model. These test results do not identify a data-center surcharge or demonstrate operational live forecasting."]),
        ("Interpretation and limitations", [
            "The study supports a descriptive historical comparison, a tested monthly price forecast and transparent fixed-usage scenarios. It cannot isolate the effect of a facility opening or transfer a Virginia utility forecast directly to Carlisle or another community.",
            "The main limitations are the unmatched provider geography, nine annual overlap years for the longer data-center comparison, the missing October 2025 CPI, source revisions and reporting-delay assumptions, and the unresolved monthly-versus-annual revenue difference. Weather and natural-gas data are available for context [8,9], but this analysis does not use them to identify causal effects."])
    ]


def _report_pdf(path, annual, summary, scenarios, figures, test_report, sections):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="CaseBody", fontName="Helvetica", fontSize=10, leading=14, spaceAfter=9))
    styles.add(ParagraphStyle(name="CaseNote", fontName="Helvetica", fontSize=8, leading=10.5, spaceAfter=7))
    styles.add(ParagraphStyle(name="CaseHeading", fontName="Helvetica-Bold", fontSize=15, leading=18,
                             textColor=colors.HexColor("#183f66"), spaceBefore=9, spaceAfter=9))
    doc = SimpleDocTemplate(str(path), pagesize=letter, leftMargin=44, rightMargin=44,
                            topMargin=42, bottomMargin=43, title="Historical case study and household scenarios",
                            author="DATA 400 Capstone Team", invariant=1)
    story = []

    def paragraph(text, style="CaseBody"):
        story.append(Paragraph(escape(text), styles[style]))

    def section(index):
        heading, paragraphs = sections[index]
        story.append(Paragraph(heading, styles["CaseHeading"]))
        for text in paragraphs:
            paragraph(text)

    def figure(name, width=7.15 * inch):
        from PIL import Image as PillowImage
        with PillowImage.open(figures[name]) as source:
            height = width * source.height / source.width
        story.append(Image(str(figures[name]), width=width, height=height))

    story.append(Paragraph("Historical Case Study and Household Scenarios", styles["Title"]))
    paragraph("Dominion Virginia residential electricity prices, 2017-2025 | DATA 400 | Draft report section", "CaseNote")
    section(0)
    section(1)
    story.append(PageBreak())
    section(2)
    figure("annual_prices")
    story.append(PageBreak())
    story.append(Paragraph("Residential use and annual table", styles["CaseHeading"]))
    figure("residential_usage")
    annual_rows = [["Year", "Nominal price\n(cents/kWh)", "Real price\n(2017 cents/kWh)",
                    "Monthly kWh\nper customer", "CPI months"]]
    for row in annual.itertuples():
        real = "Unavailable" if row.cpi_months < 12 else f"{row.real_price_2017_cents_per_kwh:.2f}"
        annual_rows.append([str(row.year), f"{row.nominal_price_cents_per_kwh:.2f}", real,
                            f"{row.mean_monthly_kwh_per_customer:,.0f}", f"{row.cpi_months}/12"])
    annual_table = Table(annual_rows, colWidths=[42, 108, 124, 142, 96], hAlign="LEFT")
    annual_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183f66")),
                                     ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                                     ("FONTSIZE", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 6),
                                     ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                     ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8e1e8"))]))
    story.append(annual_table)
    paragraph("Annual prices use monthly-source revenue and sales totals. Real prices require twelve CPI months; 2025 is intentionally unavailable.", "CaseNote")
    story.append(PageBreak())
    section(3)
    figure("data_center_context", width=6.65 * inch)
    story.append(PageBreak())
    section(4)
    figure("household_scenarios")
    section(5)
    rows = [["Method", "MAE (cents/kWh)", "RMSE (cents/kWh)"]]
    for key, label in [("ridge", "Ridge"), ("seasonal_naive", "Same month last year"), ("last_released", "Latest released price")]:
        values = test_report["models"][key]["overall"]
        rows.append([label, f"{values['mae_cents_per_kwh']:.3f}", f"{values['rmse_cents_per_kwh']:.3f}"])
    table = Table(rows, colWidths=[224, 144, 144], hAlign="LEFT")
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183f66")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("FONTSIZE", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                               ("TOPPADDING", (0, 0), (-1, -1), 8), ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8e1e8"))]))
    story.append(table)
    story.append(PageBreak())
    section(6)
    story.append(Paragraph("Sources and reproducibility", styles["CaseHeading"]))
    for index, (title, url) in enumerate(_SOURCES, 1):
        story.append(Paragraph(f'[{index}] <link href="{escape(url)}">{escape(title)}</link>', styles["CaseNote"]))
    paragraph("The accompanying CSVs, historical_summary.json and run.json preserve source checksums, calendar coverage, annual-source sensitivity and the independently rescored test comparison. Figures and documents are generated from the same tables. Full source URLs also appear in the editable text file.", "CaseNote")

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#526477"))
        canvas.drawString(44, 24, "DATA 400 | Historical case study | Draft for team review")
        canvas.drawRightString(letter[0] - 44, 24, str(document.page))
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer, canvasmaker=partial(Canvas, invariant=1))


def _poster_pdf(path, summary, figures, test_report):
    from reportlab.lib import colors
    from reportlab.lib.utils import ImageReader
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Paragraph, Table, TableStyle

    width, height = 36 * inch, 24 * inch
    canvas = Canvas(str(path), pagesize=(width, height), invariant=1, pageCompression=1)
    canvas.setTitle("Data Center Growth and Residential Electricity Costs")
    canvas.setAuthor("DATA 400 Capstone Team")
    navy, teal, ink = colors.HexColor("#183f66"), colors.HexColor("#267d76"), colors.HexColor("#172c3e")
    margin, gap = 48, 32
    column = (width - 2 * margin - 2 * gap) / 3
    xs = [margin + i * (column + gap) for i in range(3)]

    def text(content, x, top, span=column, size=22, leading=28, bold=False, color=ink):
        style = ParagraphStyle("poster", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                               leading=leading, textColor=color)
        paragraph = Paragraph(escape(content), style)
        _, used = paragraph.wrap(span, height)
        paragraph.drawOn(canvas, x, top - used)
        return top - used

    def picture(name, x, top):
        from PIL import Image
        with Image.open(figures[name]) as image:
            used = column * image.height / image.width
        canvas.drawImage(ImageReader(str(figures[name])), x, top - used, width=column, height=used, preserveAspectRatio=True)
        return top - used

    canvas.setFillColor(navy)
    canvas.rect(0, height - 210, width, 210, fill=1, stroke=0)
    text("Data Center Growth and Residential Electricity Costs", margin, height - 42,
         span=width - 2 * margin, size=49, leading=59, bold=True, color=colors.white)
    text("Dominion Virginia, 2017-2025: a historical case study and tested monthly price forecast", margin,
         height - 118, span=width - 2 * margin, size=27, leading=33, color=colors.white)
    text("DATA 400 | Dickinson College | Fall 2026", margin, height - 169,
         span=width - 2 * margin, size=19, leading=23, color=colors.white)
    canvas.setFont("Helvetica", 15)
    canvas.setFillColor(colors.white)
    canvas.drawRightString(width - margin, height - 186, "Poster draft | 36 x 24 inches")

    ridge = test_report["models"]["ridge"]["overall"]["mae_cents_per_kwh"]
    seasonal = test_report["models"]["seasonal_naive"]["overall"]["mae_cents_per_kwh"]
    cards = [(f"{summary['nominal_price_change_pct']:+.1f}%", "Nominal annual price, 2017-2025"),
             (f"{summary['real_price_change_pct']:+.1f}%", "Real annual price, 2017-2024"),
             (f"{ridge:.3f} cents/kWh", "Ridge average test error, 2024-2025")]
    for x, (value, label) in zip(xs, cards):
        canvas.setFillColor(colors.HexColor("#edf3f6"))
        canvas.roundRect(x, 1390, column, 100, 10, fill=1, stroke=0)
        text(value, x + 18, 1475, span=column - 36, size=41, leading=47, bold=True, color=navy)
        text(label, x + 18, 1420, span=column - 36, size=19, leading=23)

    text("Residential prices and electricity use", xs[0], 1356, size=25, leading=30, bold=True)
    text("108 residential utility-state-months. Prices use total revenue and sales; use is measured per customer-month.", xs[0], 1314)
    picture("annual_prices", xs[0], 1235)
    picture("residential_usage", xs[0], 800)
    text(f"Average use: {summary['first_monthly_use_kwh']:,.0f} to {summary['last_monthly_use_kwh']:,.0f} kWh/customer-month ({summary['usage_change_pct']:+.1f}%).", xs[0], 330, size=21, leading=26)

    text("Data-center demand: separate context", xs[1], 1356, size=25, leading=30, bold=True)
    text("Provider-wide measurements retain their source definitions. Their coverage is not verified as the VA-only residential population.", xs[1], 1314)
    picture("data_center_context", xs[1], 1225)
    canvas.setFillColor(colors.HexColor("#edf5f2"))
    canvas.roundRect(xs[1], 275, column, 250, 10, fill=1, stroke=0)
    text(f"Billing demand rose from {summary['data_center_billing_first_mw']:,.0f} to {summary['data_center_billing_last_mw']:,.0f} MW during 2017-2025.", xs[1] + 18, 504, span=column - 36, size=24, leading=31, bold=True, color=teal)
    text("Growth alongside nominal prices is a descriptive finding. These separate series do not identify a household surcharge. Lower real prices through 2024 also do not establish that data centers had no effect.", xs[1] + 18, 407, span=column - 36, size=21, leading=27)

    text("Prediction and household scenarios", xs[2], 1356, size=25, leading=30, bold=True)
    text("Frozen Ridge uses released price history and inflation. All methods are scored on the same 24 test months in 2024-2025.", xs[2], 1314)
    rows = [["Method", "MAE (cents/kWh)"]]
    for key, label in [("ridge", "Ridge"), ("seasonal_naive", "Same month last year"), ("last_released", "Latest released price")]:
        rows.append([label, f"{test_report['models'][key]['overall']['mae_cents_per_kwh']:.3f}"])
    table = Table(rows, colWidths=[column * 0.62, column * 0.38], rowHeights=[57] * 4)
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                               ("FONTSIZE", (0, 0), (-1, -1), 22), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 16), ("LINEBELOW", (0, 0), (-1, -1), 0.6, colors.HexColor("#d7dfe5"))]))
    table.wrapOn(canvas, column, 228)
    table.drawOn(canvas, xs[2], 965)
    text(f"Ridge's average test error is {100 * (1 - ridge / seasonal):.1f}% lower than repeating last year's price. This is a historical backtest, with assumed reporting delays and revised data.", xs[2], 934, size=21, leading=27)
    picture("household_scenarios", xs[2], 775)
    text("At 1,000 kWh: +1 cent/kWh = +$10 per month.", xs[2], 322, size=23, leading=29, bold=True, color=teal)
    text("Specified price changes are scenarios, not predictions of a new facility's effect.", xs[2], 282, size=19, leading=24)

    canvas.setFillColor(colors.HexColor("#f0f3f5"))
    canvas.rect(0, 0, width, 208, fill=1, stroke=0)
    notes = ("Limits: October 2025 CPI is missing, so the full-year real price is unavailable. Nominal and real headline periods differ. "
             f"Largest absolute revenue source difference: {summary['maximum_revenue_source_difference_pct']:.2f}% ({summary['maximum_revenue_source_difference_year']}); "
             f"2017 monthly-minus-annual difference: {summary['year_2017_revenue_difference_pct']:+.2f}%. "
             f"Annual-source nominal growth is {summary['reported_annual_price_change_pct']:.1f}%. Geographic mapping remains unverified. No causal effect is estimated.")
    text(notes, margin, 181, span=width - 2 * margin, size=18, leading=24)
    text("Sources: EIA-861M/861; BLS CPI-U and shutdown FAQ; Dominion Energy presentation (29 Sep 2026, p. 3); PJM 2026 accuracy workbook; Virginia JLARC (2024).", margin, 94,
         span=width - 2 * margin, size=16, leading=21)
    text("Source links, methods, CSV tables and checksums accompany this poster in the historical report and run.json.", margin, 44,
         span=width - 2 * margin, size=15, leading=19)
    canvas.showPage()
    canvas.save()


def write_historical_documents(annual, summary, scenarios, figures, test_report, output_dir):
    """Write editable report prose and deterministic report/poster PDF drafts."""
    output_dir = Path(output_dir)
    sections = _historical_sections(summary, test_report)
    lines = ["HISTORICAL CASE STUDY AND HOUSEHOLD SCENARIOS", "Draft section for team review", ""]
    for title, paragraphs in sections:
        lines.extend([title.upper(), "", *[text + "\n" for text in paragraphs]])
    lines.append("SOURCES")
    for index, (title, url) in enumerate(_SOURCES, 1):
        lines.extend([f"[{index}] {title}", url, ""])
    text_path = output_dir / "historical_report_section.txt"
    text_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report_path, poster_path = output_dir / "historical_report.pdf", output_dir / "project_poster.pdf"
    _report_pdf(report_path, annual, summary, scenarios, figures, test_report, sections)
    _poster_pdf(poster_path, summary, figures, test_report)
    return dict(report_text=text_path, report_pdf=report_path, poster_pdf=poster_path)
