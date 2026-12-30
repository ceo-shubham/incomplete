"""Interactive CLI entrypoint for ASONE."""

from __future__ import annotations

import argparse
from dataclasses import replace

from rich.console import Console
from rich.panel import Panel

from asone.brain import AsoneBrain
from asone.config import Settings, load_settings
from asone.memory import MemoryStore
from asone.safety import SafetyGate
from asone.screen_watcher import ScreenWatcher, register_screen_watcher_tools
from asone.tools.email_resend import register_resend_tools
from asone.tools.gemini_bridge import register_gemini_tools
from asone.tools.github_tools import register_github_tools
from asone.tools.google_accounts import register_google_tools
from asone.tools.laptop_tools import register_laptop_tools
from asone.tools.memory_tools import register_memory_tools
from asone.tools.registry import ToolRegistry
from asone.tools.screen_tools import register_screen_tools


def build_agent(
    settings: Settings,
    console: Console | None = None,
    watcher: ScreenWatcher | None = None,
) -> tuple[AsoneBrain, ToolRegistry]:
    """Wire together ASONE's memory, safety gate, tools, screen watcher, and Qwen brain."""
    memory = MemoryStore(settings.memory_db_path, settings.training_log_path)
    safety = SafetyGate(require_confirmation=settings.require_confirmation)
    registry = ToolRegistry()

    register_memory_tools(registry, memory)
    register_laptop_tools(registry, safety)
    register_resend_tools(registry, settings, safety)
    register_github_tools(registry, settings, safety)
    register_google_tools(registry, settings, safety)
    register_gemini_tools(registry, settings)
    register_screen_tools(registry, settings, safety)
    if watcher is not None:
        register_screen_watcher_tools(registry, watcher)

    def log_tool(name: str, args: dict) -> None:
        if console is not None:
            console.print(f"[dim]-> tool: {name}({args})[/dim]")

    brain = AsoneBrain(
        settings=settings,
        memory=memory,
        registry=registry,
        on_tool_call=log_tool,
        screen_context_provider=watcher.live_context_summary if watcher is not None else None,
    )
    return brain, registry


def main() -> None:
    """Run the ASONE terminal chat (or voice) loop."""
    parser = argparse.ArgumentParser(description="ASONE Personal AI Assistant")
    parser.add_argument("--voice", action="store_true", help="Enable push-to-talk microphone & voice output.")
    parser.add_argument("--model", type=str, default=None, help="Override Ollama chat model (e.g. qwen3.5:4b).")
    parser.add_argument("--no-confirm", action="store_true", help="Disable safety confirmation prompts (use carefully).")
    args = parser.parse_args()

    console = Console()
    settings = load_settings()
    if args.model:
        settings = replace(settings, chat_model=args.model)
    if args.no_confirm:
        settings = replace(settings, require_confirmation=False)

    brain, registry = build_agent(settings, console=console)
    voice = None
    if args.voice:
        from asone.voice import VoiceInterface

        voice = VoiceInterface(settings=settings)

    console.print(
        Panel.fit(
            f"[bold cyan]{settings.ai_name}[/bold cyan] online\n"
            f"Brain: [green]{settings.chat_model}[/green] | Vision: [green]{settings.vision_model}[/green]\n"
            f"Tools loaded: [yellow]{len(registry.names())}[/yellow] | "
            f"Confirmations: [yellow]{settings.require_confirmation}[/yellow]\n"
            "Commands: /help, /tools, /accounts, /reset, /exit",
            title="ASONE v0.1",
        )
    )

    while True:
        try:
            if voice is not None:
                input("\n[Press Enter and speak (auto-stops on silence), or Ctrl+C to quit] ")
                console.print("[cyan]Listening (GPU Whisper / OpenWhispr)...[/cyan]")
                user_text = voice.listen_once(max_seconds=12.0)
                console.print(f"[bold]You (voice):[/bold] {user_text}")
            else:
                user_text = console.input("\n[bold green]You>[/bold green] ").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]ASONE shutting down.[/dim]")
            break

        if not user_text:
            continue
        if user_text in {"/exit", "/quit"}:
            console.print("[dim]ASONE shutting down.[/dim]")
            break
        if user_text == "/reset":
            brain.reset_history()
            console.print("[yellow]Conversation context cleared.[/yellow]")
            continue
        if user_text == "/tools":
            console.print(", ".join(registry.names()))
            continue
        if user_text == "/accounts":
            console.print(registry.execute("list_google_accounts", {}))
            continue
        if user_text == "/help":
            console.print(
                "Ask ASONE anything! Examples:\n"
                "- 'Connect my personal Google account'\n"
                "- 'Check unread emails on my personal Google account'\n"
                "- 'Send an email via Resend to ...'\n"
                "- 'Look at my screen and tell me what app is open'\n"
                "- 'Open X on my screen'\n"
                "- 'Ask Gemini to draft a project proposal and email it'"
            )
            continue

        try:
            reply = brain.chat(user_text)
            console.print(f"\n[bold cyan]{settings.ai_name}>[/bold cyan] {reply}")
            if voice is not None:
                voice.speak(reply)
        except Exception as exc:
            console.print(f"[bold red]Error:[/bold red] {exc}")


if __name__ == "__main__":
    main()
