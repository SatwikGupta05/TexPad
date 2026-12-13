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
      backgroundColor: "#16161a"
    },
    ".cm-content": {
      caretColor: "#ffffff",
      padding: "14px 0",
      lineHeight: "1.65"
    },
    ".cm-cursor, .cm-dropCursor": {
      borderLeftColor: "#ffffff"
    },
    "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection":
      {
        backgroundColor: "rgba(255, 255, 255, 0.14)"
      },
    ".cm-activeLine": {
      backgroundColor: "rgba(255, 255, 255, 0.035)"
    },
    ".cm-gutters": {
      backgroundColor: "#16161a",
      color: "#52525b",
      borderRight: "1px solid rgba(255, 255, 255, 0.06)",
      paddingRight: "6px"
    },
    ".cm-activeLineGutter": {
      backgroundColor: "transparent",
      color: "#e4e4e7"
    }
  },
  { dark: true }
);

export const monochromeHighlightStyle = syntaxHighlighting(
  HighlightStyle.define([
    { tag: t.keyword, color: "#ffffff", fontWeight: "600" },
    { tag: t.tagName, color: "#d4d4d8" },
    { tag: t.comment, color: "#71717a", fontStyle: "italic" },
    { tag: t.number, color: "#f4f4f5", fontWeight: "500" },
    { tag: t.bracket, color: "#8e8e98" },
    { tag: t.operator, color: "#a1a1aa" }
  ])
);
