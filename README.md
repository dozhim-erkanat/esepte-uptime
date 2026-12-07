# esepte-uptime

Outside watcher for the cloud-003 server: every ~5 minutes GitHub Actions checks from the internet that the server
answers and that its internal monitor is alive, and posts to the WhatsApp alerts group if not.
Addresses and keys are repository secrets. See `watcher.py`.
