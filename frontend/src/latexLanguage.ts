import { StreamLanguage } from "@codemirror/language";

interface LatexState {
  inComment: boolean;
}

export const latexLanguage = StreamLanguage.define<LatexState>({
  startState: () => ({ inComment: false }),
  token(stream) {
    if (stream.sol()) {
      // Reset single-line state if needed
    }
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
