// FreshGuard Reports Controller (Real Backend Report Generation)

document.addEventListener("DOMContentLoaded", async () => {
  await Auth.ready();
});

window.viewReportPreview = async (reportType) => {
  const modal = document.getElementById("report-preview-modal");
  const titleEl = document.getElementById("preview-title");
  const bodyEl = document.getElementById("preview-body-content");
  const dlBtn = document.getElementById("download-from-preview-btn");

  titleEl.textContent = `${reportType.toUpperCase()} REPORT PREVIEW`;
  bodyEl.textContent = "Loading report from database...";
  modal.classList.add("active");

  try {
    const report = await API.getReport(reportType);
    bodyEl.textContent = report.content;
    dlBtn.onclick = () => triggerSimulatedDownload(reportType, "txt", report.content);
  } catch (err) {
    bodyEl.textContent = `Error generating report: ${err.message}`;
  }
};

window.closePreviewModal = () => {
  document.getElementById("report-preview-modal").classList.remove("active");
};

window.triggerSimulatedDownload = async (reportType, format, preloadedContent = null) => {
  try {
    const textData = preloadedContent || (await API.getReport(reportType)).content;
    const ext = format === "xlsx" ? "csv" : "txt";
    const blob = new Blob([textData], { type: "text/plain;charset=utf-8" });
    const url = window.URL.createObjectURL(blob);

    const link = document.createElement("a");
    link.href = url;
    link.download = `freshguard_${reportType}_report.${ext}`;
    document.body.appendChild(link);
    link.click();

    setTimeout(() => {
      document.body.removeChild(link);
      window.URL.revokeObjectURL(url);
    }, 100);
  } catch (err) {
    alert(`Failed to export report: ${err.message}`);
  }
};
