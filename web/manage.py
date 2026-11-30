#!/usr/bin/env python
"""Django command line tool.  Example:  python web/manage.py check_db"""
import os
import sys

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "p2cweb.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)
