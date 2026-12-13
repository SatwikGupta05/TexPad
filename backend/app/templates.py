"""Default LaTeX template files for newly created projects."""

from __future__ import annotations


def default_main_tex(project_name: str) -> str:
    """Return a clean starter LaTeX document with title block, section, and bibliography stub."""
    safe_title = project_name.replace("{", "").replace("}", "").strip() or "Untitled Document"
    return f"""\\documentclass[11pt]{{article}}
\\usepackage[utf8]{{inputenc}}
\\usepackage[T1]{{fontenc}}
\\usepackage[margin=1in]{{geometry}}
\\usepackage{{graphicx}}
\\graphicspath{{{{figures/}}}}
\\usepackage{{amsmath, amssymb}}
\\usepackage{{hyperref}}

\\title{{{safe_title}}}
\\author{{Author Name}}
\\date{{\\today}}

\\begin{{document}}

\\maketitle

\\begin{{abstract}}
A concise summary of your document goes here. Edit \\texttt{{main.tex}} and click \\textbf{{Compile}} to generate a PDF preview.
\\end{{abstract}}

\\section{{Introduction}}
Welcome to your new LaTeX project. You can write mathematics inline such as $E = mc^2$, or as a displayed equation:
\\begin{{equation}}
    \\int_0^\\infty e^{{-x^2}}\\,dx = \\frac{{\\sqrt{{\\pi}}}}{{2}}.
\\end{{equation}}

To reference a figure uploaded into \\texttt{{figures/}}, use the insert helper in the file tree or add a \\texttt{{figure}} environment. For citations, see \\cite{{sample2026}}.

\\begin{{thebibliography}}{{9}}
\\bibitem{{sample2026}}
Example Author,
\\textit{{Starter Bibliography Stub}},
2026.
\\end{{thebibliography}}

\\end{{document}}
"""
