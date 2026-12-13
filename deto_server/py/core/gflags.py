"""Flags that switch optional behaviour on.

To change one, edit its value here and restart the server
(make stop && make start).
"""

# After a WebFetch result has reached the agent, fetch the raw page again in
# the background and check that too: hidden text, and what the commands on
# the page would do. Off until you turn it on.
WEB_RAW_CHECK = False
