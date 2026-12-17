# Ollama for our CPU test server only. Ollama tells llama.cpp to enlarge every picture for a Qwen vision model to at
# least 1,024 tokens. On one slow core that is four minutes a picture, so here the floor is 256. The client's machine
# runs Ollama as published. Every model also runs on one thread: on a crowded machine one thread writes about twice
# as fast as three, and one caller's three threads starve every other model.
FROM ollama/ollama:0.40.22
RUN mv /usr/lib/ollama/llama-server /usr/lib/ollama/llama-server.real
COPY llama-server /usr/lib/ollama/llama-server
RUN chmod 755 /usr/lib/ollama/llama-server
