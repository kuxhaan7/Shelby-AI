"""Evaluation dataset for Shelby — question / ground-truth pairs."""

EVAL_DATASET = [
    {
        "question": "What is Shelby?",
        "context": (
            "Shelby is an autonomous AI assistant built on the Claude API. "
            "It features persistent memory, recurring heartbeats, tool use, "
            "and a web chat interface."
        ),
        "ground_truth": (
            "Shelby is an autonomous Claude-powered AI agent with persistent memory, "
            "heartbeat loops, tool use, and a web chat interface."
        ),
    },
    {
        "question": "How does Shelby remember things across sessions?",
        "context": (
            "Shelby keeps structured facts about the user, such as name, job, and "
            "preferences, as key-value pairs in a persistent memory store that "
            "survives restarts. It reads them back at the start of a conversation."
        ),
        "ground_truth": (
            "Shelby saves structured key-value facts about the user in a persistent "
            "memory store and reads them back at the start of each conversation."
        ),
    },
    {
        "question": "What tools can Shelby use?",
        "context": (
            "Shelby's tool suite includes: get_current_time, calculate, "
            "web_search, and write_memory. Tool definitions follow the "
            "Anthropic function-calling schema."
        ),
        "ground_truth": (
            "Shelby can call tools including get_current_time, calculate, "
            "web_search, and write_memory using Claude's function-calling API."
        ),
    },
    {
        "question": "What API does Shelby expose?",
        "context": (
            "Shelby runs a FastAPI server with endpoints: POST /chat, "
            "POST /chat/stream, GET /health."
        ),
        "ground_truth": (
            "Shelby exposes a FastAPI REST API with chat (including streaming) "
            "and a health endpoint."
        ),
    },
]
