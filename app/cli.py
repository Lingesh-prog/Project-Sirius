"""Terminal interface for the Sirius Focus task tool."""

from app.ai import AIConfigurationError
from app.ai.client import create_interactive_client
from app.core.assistant import format_tasks, handle_command
from app.core.conversation import ConversationContext
from app.tools.tasks.service import add_task, complete_task, get_tasks
from app.voice.interfaces import VoiceError
from app.voice.service import VoiceSession, VoiceState


def _create_optional_ai_client():
    """Return an AI client when configured, or None when AI stays disabled."""
    try:
        return create_interactive_client()
    except AIConfigurationError:
        return None


def display_tasks():
    print(f"\n{format_tasks(get_tasks())}")


def create_task():
    print("\n========== NEW TASK ==========")

    title = input("Task title: ").strip()

    if not title:
        print("Task title cannot be empty.")
        return

    description = input("Description (optional): ").strip()
    due_date = input("Due date (YYYY-MM-DD, optional): ").strip()

    print("\nPriority:")
    print("1. Low")
    print("2. Medium")
    print("3. High")

    priority_choice = input("Choose priority: ").strip()

    priorities = {
        "1": "Low",
        "2": "Medium",
        "3": "High",
    }

    priority = priorities.get(priority_choice, "Medium")

    try:
        task_id = add_task(title, description, due_date or None, priority)
    except ValueError as error:
        print(error)
        return

    print(f"\nTask created successfully! ID: {task_id}")


def complete_existing_task():
    display_tasks()

    try:
        task_id = int(input("\nEnter task ID to complete: "))
    except ValueError:
        print("Please enter a valid task ID.")
        return

    if complete_task(task_id):
        print("Task completed!")
    else:
        print("Task not found.")


def delete_existing_task(conversation):
    display_tasks()
    raw_id = input("\nEnter task ID to delete: ").strip()
    if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id) > 18:
        print("Please enter a valid task ID.")
        return
    print(handle_command(f"delete task {raw_id}", conversation=conversation))


def show_menu():
    print("""
+--------------------------------+
|         PROJECT SIRIUS         |
|          SIRIUS FOCUS          |
+--------------------------------+

1. Add Task
2. View Tasks
3. Complete Task
4. Delete Task
5. Exit
""")


def run():
    """Run the Sirius Focus terminal menu."""
    print("\nSirius Focus v0.1 initialized.")
    print("Your personal task assistant is ready.")

    ai_client = _create_optional_ai_client()
    if ai_client is None:
        print("Natural-language AI mode is off (missing AI configuration).")
    else:
        print("Natural-language AI mode is on.")

    conversation = ConversationContext()

    try:
        voice = VoiceSession.from_environment(ai_client=ai_client, conversation=conversation)
        voice_error = None
    except VoiceError as error:
        voice = None
        voice_error = str(error)

    try:
        while True:
            show_menu()

            choice = input("Choose an option or enter a task command: ").strip()

            if choice.lower() == "voice" or choice.lower().startswith("voice "):
                _voice_command(choice, voice, voice_error)
            elif not choice or (choice.isdecimal() and choice not in {"1", "2", "3", "4", "5"}):
                print("Choose a menu option or enter a command.")
            elif choice == "1":
                create_task()
            elif choice == "2":
                display_tasks()
            elif choice == "3":
                complete_existing_task()
            elif choice == "4":
                delete_existing_task(conversation)
            elif choice == "5":
                print("\nSirius shutting down...")
                print("Goodbye.")
                break
            else:
                agent_trace = []
                response = handle_command(
                    choice,
                    ai_client=ai_client,
                    conversation=conversation,
                    agent_trace=agent_trace,
                )
                for trace_block in agent_trace:
                    print(f"\n{trace_block}")
                print(f"\n{response}")

    finally:
        if voice is not None:
            voice.shutdown()



def _voice_command(choice, voice, voice_error):
    option = choice.lower().split()[1:]
    if voice is None:
        print(voice_error)
    elif option == ["start"]:
        def show_state(state):
            if state in {VoiceState.LISTENING, VoiceState.PROCESSING, VoiceState.SPEAKING}:
                print(f"Voice {state.value}...", flush=True)

        result = voice.run_turn(on_state=show_state)
        print(result.text)
        if result.feedback:
            print(result.feedback)
    elif option == ["status"]:
        print(voice.status())
    elif option == ["on"]:
        voice.enabled = True
        print("Manual voice input is on. Type voice start to begin recording.")
    elif option in (["off"], ["stop"]):
        voice.stop_turn()
        if option == ["off"]:
            voice.enabled = False
        print("Voice interaction stopped. You can type a command.")
    elif option == ["speak", "on"]:
        voice.speech_enabled = True
        print("Spoken voice responses are on.")
    elif option == ["speak", "off"]:
        voice.speech_enabled = False
        print("Spoken voice responses are off.")
    else:
        print("Voice commands: voice status, voice on, voice start, voice stop, voice off, voice speak on/off.")
