#!/usr/bin/env bash
# Start the graphical interface (Linux / macOS / server)
cd "$(dirname "$0")"
streamlit run app/Home.py "$@"
