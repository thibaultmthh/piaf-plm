// Lightweight, safe Markdown -> HTML renderer (zero dependencies)

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function inlineMd(text) {
  let out = escapeHtml(text);
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1 ↗</a>');
  return out;
}

export function renderMarkdown(md) {
  if (!md) return "";
  const lines = md.split(/\r?\n/);
  const html = [];
  let inList = false;
  let inTable = false;

  const closeList = () => {
    if (inList) { html.push("</ul>"); inList = false; }
  };
  const closeTable = () => {
    if (inTable) { html.push("</tbody></table></div>"); inTable = false; }
  };

  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i];
    const line = raw.trim();

    if (!line) {
      closeList();
      closeTable();
      continue;
    }

    // Markdown table
    if (line.startsWith("|") && line.endsWith("|")) {
      closeList();
      const cells = line.slice(1, -1).split("|").map((c) => c.trim());
      if (!inTable) {
        // Check if next line is separator
        const next = (lines[i + 1] ?? "").trim();
        if (next.startsWith("|") && next.includes("---")) {
          html.push('<div class="md-table-wrap"><table><thead><tr>' + cells.map((c) => `<th>${inlineMd(c)}</th>`).join("") + "</tr></thead><tbody>");
          inTable = true;
          i++; // skip separator
          continue;
        }
      } else {
        html.push("<tr>" + cells.map((c) => `<td>${inlineMd(c)}</td>`).join("") + "</tr>");
        continue;
      }
    } else {
      closeTable();
    }

    // Headings
    const hMatch = line.match(/^(#{1,3})\s+(.*)$/);
    if (hMatch) {
      closeList();
      const lvl = hMatch[1].length;
      html.push(`<h${lvl}>${inlineMd(hMatch[2])}</h${lvl}>`);
      continue;
    }

    // Bullet / numbered list
    const liMatch = line.match(/^([-*]|\d+\.)\s+(.*)$/);
    if (liMatch) {
      if (!inList) { html.push("<ul>"); inList = true; }
      html.push(`<li>${inlineMd(liMatch[2])}</li>`);
      continue;
    }

    closeList();
    html.push(`<p>${inlineMd(line)}</p>`);
  }

  closeList();
  closeTable();
  return html.join("\n");
}
