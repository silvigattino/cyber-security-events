"""Dashboard logo: an SVG shield, so it looks the same on every device (an emoji is drawn
differently by Windows, Android, iOS...)."""
import base64
from pathlib import Path

import streamlit as st

ICON = Path(__file__).with_name("shield.svg")
_SRC = "data:image/svg+xml;base64," + base64.b64encode(ICON.read_bytes()).decode("ascii")


def title(text: str) -> None:
    """Page title with the shield in front (same size and look as st.title)."""
    st.markdown(f'<h1><img src="{_SRC}" alt="" style="height:1em;vertical-align:-0.12em;'
                f'margin-right:0.35em">{text}</h1>', unsafe_allow_html=True)
