from typing import Dict, Any, List

class ResumeFormatter:
    """
    Formats raw GitHub repository data into standard resume bullet points and structural text blocks.
    """

    @staticmethod
    def format_project_bullet(repo: Dict[str, Any]) -> Dict[str, Any]:
        """
        Creates a structured dict containing title, link, tech stack, and description points.
        """
        name = repo["name"].replace("-", " ").replace("_", " ").title()
        url = repo["url"]
        description = repo["description"]
        
        # Build tech stack string
        tech_list = repo.get("languages", [])
        if repo.get("topics"):
            tech_list.extend([t for t in repo["topics"] if t not in tech_list])
        
        tech_stack_str = ", ".join(tech_list[:6]) if tech_list else (repo.get("language") or "General Software Development")
        
        bullets = [
            f"Developed {name}, a software project utilizing {tech_stack_str}.",
            f"Features & Capabilities: {description}",
        ]
        
        if repo.get("stars", 0) > 0:
            bullets.append(f"Gained community recognition with {repo['stars']} star(s) on GitHub.")

        return {
            "title": name,
            "url": url,
            "tech_stack": tech_stack_str,
            "description": description,
            "bullets": bullets
        }

    @staticmethod
    def format_text_block(formatted_project: Dict[str, Any]) -> str:
        """
        Renders a plain text representation of the formatted project entry.
        """
        title = formatted_project["title"]
        url = formatted_project["url"]
        tech = formatted_project["tech_stack"]
        bullets = formatted_project["bullets"]

        lines = [
            f"• {title} | {tech}",
            f"  Link: {url}"
        ]
        for bullet in bullets:
            lines.append(f"  - {bullet}")
        
        return "\n".join(lines) + "\n\n"
