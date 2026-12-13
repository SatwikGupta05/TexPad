export interface OutlineSection {
  id: string;
  title: string;
  level: number;
  line: number;
}

const SECTION_COMMANDS: Record<string, number> = {
  part: 0,
  chapter: 0,
  section: 0,
  subsection: 1,
  subsubsection: 2
};

function stripOuterBracesAndCommands(raw: string): string {
  return raw
    .replace(/\\[a-zA-Z@]+\*?\{([^}]*)\}/g, "$1")
    .replace(/[{}]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function extractBraceContent(line: string, openIdx: number): string | null {
  if (line[openIdx] !== "{") return null;
  let depth = 0;
  for (let i = openIdx; i < line.length; i++) {
    if (line[i] === "{") depth++;
    else if (line[i] === "}") {
      depth--;
      if (depth === 0) {
        return line.slice(openIdx + 1, i);
      }
    }
  }
  return line.slice(openIdx + 1);
}

export function parseLatexOutline(source: string): OutlineSection[] {
  if (!source) return [];
  const lines = source.split(/\r?\n/);
  const sections: OutlineSection[] = [];

  for (let i = 0; i < lines.length; i++) {
    const rawLine = lines[i];
    // Strip unescaped comments
    const commentIdx = rawLine.search(/(?<!\\)%/);
    const line = commentIdx >= 0 ? rawLine.slice(0, commentIdx) : rawLine;
    const trimmed = line.trim();
    if (!trimmed) continue;

    if (/\\begin\{abstract\}/.test(trimmed)) {
      sections.push({
        id: `sec-${i + 1}-abstract`,
        title: "Abstract",
        level: 0,
        line: i + 1
      });
      continue;
    }

    if (/\\begin\{thebibliography\}/.test(trimmed)) {
      sections.push({
        id: `sec-${i + 1}-bib`,
        title: "References",
        level: 0,
        line: i + 1
      });
      continue;
    }

    const cmdMatch = /\\(part|chapter|section|subsection|subsubsection)\*?(?:\[[^\]]*\])?\s*\{/.exec(
      trimmed
    );
    if (!cmdMatch) continue;

    const cmdName = cmdMatch[1];
    const openBracePos = trimmed.indexOf("{", cmdMatch.index);
    const inner = extractBraceContent(trimmed, openBracePos);
    const title = inner ? stripOuterBracesAndCommands(inner) : cmdName;
    if (!title) continue;

    sections.push({
      id: `sec-${i + 1}-${cmdName}`,
      title,
      level: SECTION_COMMANDS[cmdName] ?? 0,
      line: i + 1
    });
  }

  return sections;
}
