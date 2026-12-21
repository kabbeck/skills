#!/usr/bin/env python3
"""jira.py — read, search and comment on Jira Cloud issues from the shell.

    jira.py PROJ-123                      # same as: jira.py show PROJ-123
    jira.py show PROJ-123 --comments 0    # all comments
    jira.py search 'assignee = currentUser() AND statusCategory != Done'
    jira.py comment PROJ-123 --text 'Deployed to staging.'
    jira.py reply PROJ-123 10042 --text 'Agreed.'
    jira.py whoami

Settings: JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN (see README.md).
"""

import sys

from jira_cli.cli import main

if __name__ == "__main__":
    sys.exit(main())
