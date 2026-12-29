from github import Github


def list_branches(repo_name: str) -> list[str]:
    g = Github()
    repo = g.get_repo(repo_name)
    return [b.name for b in repo.get_branches()]

def list_repositories(owner: str) -> list[dict]:
    g = Github()
    user = g.get_user(owner)
    return [{"name": r.name, "url": r.html_url} for r in user.get_repos()]
