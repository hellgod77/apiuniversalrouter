# 15.6.3-r5.20.14

- Run console speech previews in server-side background jobs. The submit returns immediately; the console follows the job and retrieves the audio when ready.
- Store the preview encrypted and accessible only to the job's account for up to an hour. Concurrency and output size are bounded. The OpenAI speech API retains its existing synchronous and streaming response behavior.
- Includes the inline log and media preview release, live task navigation, and the Moonshine clone reference transcription fix.
