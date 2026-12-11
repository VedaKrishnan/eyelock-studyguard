from io import BytesIO
from typing import Sequence

import matplotlib
matplotlib.use("Agg")
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure


def generate_progress_chart_png(
    *,
    title: str,
    subtitle: str,
    bucket_labels: Sequence[str],
    study_minutes: Sequence[float],
    attention_scores: Sequence[float | None],
    quiz_scores: Sequence[float | None],
    correct_count: int = 0,
    incorrect_count: int = 0,
    subject_names: Sequence[str] = (),
    subject_scores: Sequence[float] = (),
) -> bytes:
    """Render a multi-panel PNG progress graph in EyeLock dark navy, electric blue, and cyan."""
    fig = Figure(figsize=(8.6, 4.8), dpi=140, facecolor="#070B19")
    canvas = FigureCanvasAgg(fig)

    gs = fig.add_gridspec(2, 2, hspace=0.45, wspace=0.28, top=0.84, bottom=0.12, left=0.08, right=0.96)
    fig.suptitle(title, color="#F8FAFC", fontsize=12, fontweight="bold", x=0.08, ha="left", y=0.96)
    fig.text(0.08, 0.90, subtitle, color="#94A3B8", fontsize=8.5, ha="left")

    labels = list(bucket_labels) or ["Today"]
    x_idx = list(range(len(labels)))
    mins = list(study_minutes) or [0.0]

    # Panel 1: Study Minutes bar chart
    ax1 = fig.add_subplot(gs[0, 0], facecolor="#0F172A")
    ax1.bar(x_idx, mins, color="#3B82F6", width=0.55)
    ax1.set_title("Study Duration (min)", color="#E2E8F0", fontsize=9.5, pad=6)
    ax1.set_xticks(x_idx)
    ax1.set_xticklabels(labels, color="#94A3B8", fontsize=7, rotation=20 if len(labels) > 4 else 0)
    ax1.tick_params(axis="y", colors="#94A3B8", labelsize=7)
    ax1.grid(axis="y", color="#1E293B", linestyle="--", linewidth=0.6)
    for s in ("top", "right"):
        ax1.spines[s].set_visible(False)
    for s in ("bottom", "left"):
        ax1.spines[s].set_color("#334155")

    # Panel 2: Attention & Quiz Trend
    ax2 = fig.add_subplot(gs[0, 1], facecolor="#0F172A")
    att_pts = [(i, v) for i, v in enumerate(attention_scores) if v is not None]
    quiz_pts = [(i, v) for i, v in enumerate(quiz_scores) if v is not None]
    if att_pts:
        ax2.plot([p[0] for p in att_pts], [p[1] for p in att_pts], color="#22D3EE", marker="o", linewidth=2, label="Attention %")
    if quiz_pts:
        ax2.plot([p[0] for p in quiz_pts], [p[1] for p in quiz_pts], color="#10B981", marker="s", linewidth=2, label="Quiz %")
    if not att_pts and not quiz_pts:
        ax2.text(0.5, 0.5, "No trend scores yet", color="#64748B", fontsize=8, ha="center", va="center", transform=ax2.transAxes)
    else:
        ax2.legend(loc="lower right", fontsize=7, frameon=False, labelcolor="#E2E8F0")
    ax2.set_ylim(0, 105)
    ax2.set_title("Attention & Quiz Trend (%)", color="#E2E8F0", fontsize=9.5, pad=6)
    ax2.set_xticks(x_idx)
    ax2.set_xticklabels(labels, color="#94A3B8", fontsize=7, rotation=20 if len(labels) > 4 else 0)
    ax2.tick_params(axis="y", colors="#94A3B8", labelsize=7)
    ax2.grid(axis="y", color="#1E293B", linestyle="--", linewidth=0.6)
    for s in ("top", "right"):
        ax2.spines[s].set_visible(False)
    for s in ("bottom", "left"):
        ax2.spines[s].set_color("#334155")

    # Panel 3: Subject-wise Performance
    ax3 = fig.add_subplot(gs[1, 0], facecolor="#0F172A")
    if subject_names:
        s_idx = list(range(len(subject_names)))
        s_colors = ["#10B981" if v >= 75 else "#22D3EE" if v >= 55 else "#F59E0B" for v in subject_scores]
        ax3.bar(s_idx, list(subject_scores), color=s_colors, width=0.5)
        ax3.set_xticks(s_idx)
        ax3.set_xticklabels([n[:12] for n in subject_names], color="#94A3B8", fontsize=7, rotation=15)
        ax3.set_ylim(0, 105)
    else:
        ax3.text(0.5, 0.5, "No subject scores yet", color="#64748B", fontsize=8, ha="center", va="center", transform=ax3.transAxes)
    ax3.set_title("Subject-Wise Performance (%)", color="#E2E8F0", fontsize=9.5, pad=6)
    ax3.tick_params(axis="y", colors="#94A3B8", labelsize=7)
    ax3.grid(axis="y", color="#1E293B", linestyle="--", linewidth=0.6)
    for s in ("top", "right"):
        ax3.spines[s].set_visible(False)
    for s in ("bottom", "left"):
        ax3.spines[s].set_color("#334155")

    # Panel 4: Correct vs Incorrect Answers
    ax4 = fig.add_subplot(gs[1, 1], facecolor="#0F172A")
    if correct_count + incorrect_count > 0:
        ax4.bar(["Correct", "Incorrect"], [correct_count, incorrect_count], color=["#10B981", "#EF4444"], width=0.45)
        ax4.tick_params(axis="x", colors="#E2E8F0", labelsize=8)
    else:
        ax4.text(0.5, 0.5, "No quiz answers recorded", color="#64748B", fontsize=8, ha="center", va="center", transform=ax4.transAxes)
    ax4.set_title("Quiz Accuracy (Correct vs Incorrect)", color="#E2E8F0", fontsize=9.5, pad=6)
    ax4.tick_params(axis="y", colors="#94A3B8", labelsize=7)
    ax4.grid(axis="y", color="#1E293B", linestyle="--", linewidth=0.6)
    for s in ("top", "right"):
        ax4.spines[s].set_visible(False)
    for s in ("bottom", "left"):
        ax4.spines[s].set_color("#334155")

    buf = BytesIO()
    canvas.print_png(buf)
    return buf.getvalue()


def generate_report_pdf_bytes(
    *,
    report_title: str,
    subtitle: str,
    metrics: list[tuple[str, str]],
    comparison_notes: str,
    improvement_areas: list[str],
    chart_png_bytes: bytes,
) -> bytes:
    """Build a valid multi-section PDF study report with metrics summary and embedded progress graphs."""
    pdf_buf = BytesIO()
    with PdfPages(pdf_buf) as pdf:
        fig = Figure(figsize=(8.27, 11.69), dpi=150, facecolor="#FFFFFF")
        FigureCanvasAgg(fig)
        fig.text(0.07, 0.95, "EyeLock StudyGuard — Parent Performance Report", color="#0F172A", fontsize=15, fontweight="bold")
        fig.text(0.07, 0.925, report_title, color="#1D4ED8", fontsize=12, fontweight="bold")
        fig.text(0.07, 0.905, subtitle, color="#475569", fontsize=9.5)

        y = 0.865
        for k, v in metrics[:12]:
            fig.text(0.07, y, str(k), color="#334155", fontsize=9.5, fontweight="bold")
            fig.text(0.38, y, str(v), color="#0F172A", fontsize=9.5)
            y -= 0.025

        y -= 0.015
        fig.text(0.07, y, "Comparison vs Previous Sessions:", color="#1D4ED8", fontsize=10, fontweight="bold")
        y -= 0.022
        fig.text(0.07, y, comparison_notes[:130], color="#1E293B", fontsize=9)

        y -= 0.03
        fig.text(0.07, y, "Areas Needing Improvement:", color="#B45309", fontsize=10, fontweight="bold")
        for area in improvement_areas[:4]:
            y -= 0.02
            fig.text(0.09, y, f"• {area[:115]}", color="#334155", fontsize=8.8)

        # Embed rendered progress chart image on lower half of PDF page
        import matplotlib.image as mpimg

        img = mpimg.imread(BytesIO(chart_png_bytes), format="png")
        img_ax = fig.add_axes([0.06, 0.06, 0.88, 0.42])
        img_ax.imshow(img)
        img_ax.axis("off")

        pdf.savefig(fig)
    return pdf_buf.getvalue()
