Run a JSON HTTP service. GET /note reads a fresh note {"text":"","revision":0}.
PUT /note takes {"text":string,"revision":integer}. Update only if revision is current.
Respond 200 with updated text and revision plus one, else 409 with unchanged current note.
The state is in memory and each new process starts empty.
