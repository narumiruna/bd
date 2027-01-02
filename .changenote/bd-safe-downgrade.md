---
codemode: patch
---

Stop the daemon before exporting for legacy bd. The legacy exporter refuses homes with Agent metadata or recovery guards. Use a pre-migration backup instead. Standalone mode cannot open daemon-managed journals. It uses ~/.bd/standalone/sessions on new installations and when the daemon owns the original journals. Resume these conversations with bd --no-daemon -r ID.
