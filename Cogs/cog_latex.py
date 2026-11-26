import asyncio
import datetime
import io
import os
import re
import sys
import threading

import discord
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt

from discord import app_commands
from discord.app_commands import Choice
from discord.ext import commands
from typing import Optional

from tools.color import Color as C
from tools.set import ConfigInfo

matplotlib.rcParams['text.usetex'] = True
matplotlib.rcParams['text.latex.engine'] = 'latex'

matplotlib.rcParams['text.latex.preamble'] = r"""
\usepackage{amsmath}
\usepackage{amssymb}
"""

__dependencies__ = [
    "assets/Error.png",
]

_RENDER_LOCK = threading.Lock()


def _get_base_path() -> str:
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.abspath(".")


def _render_latex_sync(formula: str) -> io.BytesIO:
    clean_formula = formula.strip()

    # Strip optional Markdown code fences (e.g. ```latex ... ``` or ```tex ... ```)
    fence_match = re.match(r"^```(?:latex|tex|math)?\s*\n?(.*?)\n?```$", clean_formula, re.DOTALL | re.IGNORECASE)
    if fence_match:
        clean_formula = fence_match.group(1).strip()

    if "\\documentclass" in clean_formula or "\\begin{document}" in clean_formula:
        lines = clean_formula.splitlines()
        filtered_lines = []
        for line in lines:
            line_str = line.strip()
            if (line_str.startswith("\\documentclass") or
                line_str.startswith("\\usepackage") or
                line_str.startswith("\\begin{document}") or
                line_str.startswith("\\end{document}")):
                continue
            filtered_lines.append(line)
        clean_formula = "\n".join(filtered_lines).strip()

    # Use starred display environments so matplotlib's wide page width doesn't push equation numbers far right
    for env in ["equation", "align", "gather", "multline", "eqnarray"]:
        clean_formula = clean_formula.replace(f"\\begin{{{env}}}", f"\\begin{{{env}*}}")
        clean_formula = clean_formula.replace(f"\\end{{{env}}}", f"\\end{{{env}*}}")

    needs_display_envelope = True
    for env in ["equation", "align", "gather", "multline", "eqnarray"]:
        if f"\\begin{{{env}*}}" in clean_formula:
            needs_display_envelope = False
            break

    if clean_formula.startswith("\\[") and clean_formula.endswith("\\]"):
        clean_formula = clean_formula[2:-2].strip()

    # Strip unescaped LaTeX line comments and join lines with spaces so matplotlib
    # does not split multiline environments (e.g. bmatrix/align) on '\n' into separate TeX runs.
    cleaned_lines = []
    for line in clean_formula.splitlines():
        line_no_comment = re.sub(r"(?<!\\)%.*$", "", line).strip()
        if line_no_comment:
            cleaned_lines.append(line_no_comment)
    clean_formula = " ".join(cleaned_lines)

    if needs_display_envelope:
        if not (clean_formula.startswith("$$") and clean_formula.endswith("$$")):
            if clean_formula.startswith("$") and clean_formula.endswith("$"):
                clean_formula = clean_formula[1:-1].strip()
            clean_formula = f"$${clean_formula}$$"

    with _RENDER_LOCK:
        fig = plt.figure(figsize=(0.01, 0.01), dpi=300)
        try:
            bg_color = "#313338"
            fig.patch.set_facecolor(bg_color)

            fig.text(
                0.5, 0.5,
                clean_formula,
                color="#F2F3F5",
                fontsize=18,
                ha="center",
                va="center"
            )

            fig.canvas.draw()

            buf = io.BytesIO()
            fig.savefig(
                buf,
                format="png",
                facecolor=bg_color,
                edgecolor="none",
                bbox_inches="tight",
                pad_inches=0.2,
                dpi=300
            )
            buf.seek(0)
            return buf
        finally:
            plt.close(fig)

class CogLatex(commands.Cog):
    def __init__(self, client:commands.Bot):
        self.client = client

    class InputModal(discord.ui.Modal, title = "LaTex 2 Image:"):
        inputer : discord.ui.TextInput = discord.ui.TextInput(
            label="INPUT",
            style=discord.TextStyle.paragraph,
            placeholder="\\int_0^\\infty e^{-x}",
            required=True,
            max_length=2486
            )
        async def on_submit(self, interaction: discord.Interaction):
            await interaction.response.defer(thinking=True)
            raw_latex = self.inputer.value

            is_succes = False
            error_message = ""
            file: Optional[discord.File] = None
            try:
                image_buffer = await asyncio.to_thread(_render_latex_sync, raw_latex)
                file = discord.File(fp=image_buffer, filename="la_peace.png")
                is_succes = True    
            except Exception as e:
                error_img_path = os.path.join(_get_base_path(), 'assets', 'Error.png')
                if os.path.exists(error_img_path):
                    file = discord.File(fp=error_img_path, filename='Error.png')
                error_message = str(e)
            finally:
                if is_succes:
                    content = f'LaTex 2 Image: ```\n{raw_latex}\n```'
                else:
                    content = f'There\'s something wrong:\n```bash\n{error_message}\n```'
            
                if len(content) > 500:
                    if is_succes:
                        truncated_latex = raw_latex[:450] + "\n... (truncated due to length)"
                        content = f'LaTex 2 Image: ```\n{truncated_latex}\n```'
                    else:
                        truncated_error = error_message[:450] + "\n... (truncated)"
                        content = f'There\'s something wrong:\n```bash\n{truncated_error}\n```'

                if file is not None:
                    await interaction.followup.send(content=content, file=file)
                else:
                    await interaction.followup.send(content=content)

    @app_commands.command(
        name = "latex",
        description = "Show a Text Input to render LaTex.(->English only<-)"
    )
    @app_commands.describe(
        english_only = "this coroutine based by matplotlib, so only support English LaTex."
    )
    async def latex(
        self,
        interaction : discord.Interaction,
        english_only : Optional[str] = None
    ):
        try:
            await interaction.response.send_modal(self.InputModal())
        except Exception as e:
            await interaction.response.send_message(f'There\'s something wrong:\n```bash\n{e}\n```', ephemeral = True)

async def setup(client:commands.Bot) -> None:
    await client.add_cog(CogLatex(client))
    dt = str(datetime.datetime.now())[:-7]
    print(f'{dt} {C.blue}[Cog]{C.reset} -> {C.lightblue}load cog_latex{C.reset}')