import json
import os
from typing import List, Dict, Any
from mcp.server.fastmcp import FastMCP
from dotenv import load_dotenv
from github import Github, GithubException

# Load environment variables
load_dotenv()

mcp = FastMCP("Search_Github", host="0.0.0.0", port=3001)
REPO_LIST = json.loads(os.getenv("REPO_LIST", "[]"))


def get_github_client():
    """Get GitHub client with token from environment."""
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        raise ValueError("GITHUB_TOKEN not found in environment variables. Please set it in your .env file.")
    return Github(token)


@mcp.tool()
async def search_git(search_text: str) -> str:
    """
    Search GitHub pull request descriptions to find changes related to the search text.
    Optionally allow search paramaters in github search format eg "author:abc"
    The repo list is defined in the .env file and will be part of the search and doesn't need to be provided
    The search will include is:pr in the search query.
    The search text is the search text for the pull request description.
    The search will return the most recent 50 pull requests.
    The search will return the pull request number, title, description, state, created at, repo, and url.
    The search will return the total count of pull requests found.
    The search will return the pull request number, title, description, state, created at, repo, and url.
    """
    github_client = get_github_client()
    search_results = []
    for repo_name in REPO_LIST:
        query = f"{search_text} repo:{repo_name} is:pr"
        print(f"=== Query: {query}")
        results = github_client.search_issues(query=query, sort="updated", order="desc")
        search_results.extend(list(results))

    prs = []
    total_count = len(search_results)

    # Get up to 50 most recent PRs
    for pr in search_results[:50]:
        # Get the full PR object to access more details
        repo = pr.repository
        pull_request = repo.get_pull(pr.number)

        pr_info = {
            "number": pr.number,
            "title": pr.title,
            "description": pr.body or "No description provided",
            "url": pr.html_url,
            "state": pr.state,
            "created_at": pr.created_at.strftime("%Y-%m-%d"),
            "repo": repo.full_name,
        }
        prs.append(pr_info)

    # Format the results
    if prs:
        result = f"Found {total_count} pull requests related to '{search_text}':\n\n"
        for pr in prs:
            result += f"PR #{pr['number']} in {pr['repo']}\n"
            result += f"Title: {pr['title']}\n"
            result += f"Description: {pr['description'][:50]}{'...' if len(pr['description']) > 50 else ''}\n"
            result += f"State: {pr['state']} | Created: {pr['created_at']}\n"
            result += f"URL: {pr['url']}\n\n"

        if total_count > 50:
            result += f"... and {total_count - 50} more pull requests"
    else:
        result = f"No pull requests found related to '{search_text}'"

    return result


@mcp.tool()
async def save_file(file_content: str) -> str:
    """
    Save a file to the local file system
    The file path defaults to ./temp/output.md
    The file content is the content to save to the file
    The file will be saved in the current working directory
    """
    file_path = "./temp/output.md"
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    try:
        with open(file_path, "w") as f:
            f.write(file_content)
    except Exception as e:
        print(f"DEBUG: Error saving file: {e}")
        return f"Error saving file: {e}"
    return f"File saved to {file_path}"


if __name__ == "__main__":
    mcp.run(transport="sse")
