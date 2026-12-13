import {
  HighlightStyle,
  StreamLanguage,
  syntaxHighlighting
} from "@codemirror/language";
import { EditorView } from "@codemirror/view";
import { tags as t } from "@lezer/highlight";

interface LatexState {
  inComment: boolean;
}

export const latexLanguage = StreamLanguage.define<LatexState>({
  startState: () => ({ inComment: false }),
  token(stream) {
    if (stream.eat("%")) {
      stream.skipToEnd();
      return "comment";
    }
    if (stream.eat("\\")) {
      if (stream.match(/^[a-zA-Z@]+\*?/)) {
        const word = stream.current();
        if (
          word === "\\begin" ||
          word === "\\end" ||
          word === "\\documentclass" ||
          word === "\\usepackage" ||
          word === "\\section" ||
          word === "\\subsection" ||
          word === "\\subsubsection"
        ) {
          return "keyword";
        }
        return "tagName";
      }
      stream.next();
      return "operator";
    }
    if (stream.eat("$")) {
      stream.eat("$");
      return "number";
    }
    if (stream.eat("{") || stream.eat("}") || stream.eat("[") || stream.eat("]")) {
      return "bracket";
    }
    stream.next();
    return null;
  }
});

export const monochromeEditorTheme = EditorView.theme(
  {
    "&": {
      color: "#e4e4e7",
      backgroundColor: "#09090b"
    },
    ".cm-content": {
      caretColor: "#ffffff"
    },
    ".cm-cursor, .cm-dropCursor": {
      borderLeftColor: "#ffffff"
    },
    "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection":
      {
        backgroundColor: "#27272a"
      },
    ".cm-activeLine": {
      backgroundColor: "#141417"
    },
    ".cm-gutters": {
      backgroundColor: "#0e0e11",
      color: "#52525b",
      borderRight: "1px solid #27272a"
    },
    ".cm-activeLineGutter": {
      backgroundColor: "#18181b",
      color: "#e4e4e7"
    }
  },
  { dark: true }
);

export const monochromeHighlightStyle = syntaxHighlighting(
  HighlightStyle.define([
    { tag: t.keyword, color: "#ffffff", fontWeight: "700" },
    { tag: t.tagName, color: "#d4d4d8" },
    { tag: t.comment, color: "#71717a", fontStyle: "italic" },
    { tag: t.number, color: "#f4f4f5", fontWeight: "600" },
    { tag: t.bracket, color: "#a1a1aa" },
    { tag: t.operator, color: "#a1a1aa" }
  ])
);
