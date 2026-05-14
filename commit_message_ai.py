"""commit-message-ai: AI-powered git commit message generator."""

import subprocess
import argparse
import openai
import os


def get_git_diff():
    """Get the staged git diff."""
    result = subprocess.run(
        ["git", "diff", "--cached"],
        capture_output=True,
        text=True,
    )
    return result.stdout


def get_git_log():
    """Get recent commit messages for context."""
    result = subprocess.run(
        ["git", "log", "--oneline", "-5"],
        capture_output=True,
        text=True,
    )
    return result.stdout


def generate_commit_message(diff: str, style: str = "conventional") -> str:
    """Generate a commit message from a git diff."""
    recent = get_git_log()
    system_prompt = (
        f"You are an expert at writing {style} git commit messages. "
        "Output ONLY the commit message, no explanation."
    )
    user_prompt = (
        f"Recent commits for context:\n{recent}\n\n"
        f"Generate a {style} commit message for this diff:\n{diff[:3000]}"
    )
    client = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
        max_tokens=100,
    )
    return response.choices[0].message.content.strip()


def main():
    parser = argparse.ArgumentParser(description="AI git commit message generator")
    parser.add_argument("--commit", action="store_true", help="Auto-commit")
    parser.add_argument(
        "--style",
        default="conventional",
        choices=["conventional", "short", "descriptive"],
    )
    args = parser.parse_args()

    diff = get_git_diff()
    if not diff:
        print("No staged changes found. Stage your files with `git add` first.")
        return 1

    message = generate_commit_message(diff, args.style)
    print(f"\nðŸ“ Suggested commit message:\n{'â”€' * 40}\n{message}\n{'â”€' * 40}")

    if args.commit:
        subprocess.run(["git", "commit", "-m", message])
        print("âœ… Committed!")
    else:
        print("\nðŸ’¡ Run with `--commit` flag to commit directly.")

    return 0


if __name__ == "__main__":
    exit(main())