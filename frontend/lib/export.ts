export function downloadText(filename: string, text: string, type: string) {
  const blob = new Blob([text], { type });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function exportJson(data: unknown, filename = "codeguard-report.json") {
  downloadText(filename, JSON.stringify(data, null, 2), "application/json");
}

export function exportMarkdown(title: string, sections: { heading: string; body: string }[]) {
  const markdown = `# ${title}\n\n${sections.map((s) => `## ${s.heading}\n\n${s.body}`).join("\n\n")}\n`;
  downloadText("codeguard-report.md", markdown, "text/markdown");
}
