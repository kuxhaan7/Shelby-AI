"""The data-quality loop: inspect, repair and score broken data.

  generic.py   any single CSV: profile, clean, score (every change goes in a changelog)
  graph.py     the same loop as a LangGraph state machine that quarantines rows it would
               otherwise have to invent values for, so the final score is earned
  drift.py     remembers a recurring file's columns and flags when they change
  generate_broken.py, profiler.py, cleaner.py, evaluate.py
               the built-in two-table demo (a CRM export and an ERP export that must join)
"""
