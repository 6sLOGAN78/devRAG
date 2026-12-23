"""Decoded email envelope and actual MIME-part provenance, independent of page geometry."""

from dataclasses import dataclass

# Every chunk repeats the envelope, so long lists are cut to keep it a small share of the chunk budget (audit R2 WR-08). The full
# recipient list and attachment names stay on the envelope itself.
PREFIX_RECIPIENTS = 5
PREFIX_ATTACHMENTS = 5


@dataclass(frozen=True)
class IgnoredAttachment:
    name: str
    content_type: str
    part_path: str


@dataclass(frozen=True)
class EmailEnvelope:
    sender: str
    recipients: tuple[str, ...]
    subject: str
    date: str
    message_id: str
    part_path: str
    attachments: tuple[IgnoredAttachment, ...] = ()

    def prefix(self) -> str:
        shown = ", ".join(self.recipients[:PREFIX_RECIPIENTS])
        if len(self.recipients) > PREFIX_RECIPIENTS:
            shown += f" (+{len(self.recipients) - PREFIX_RECIPIENTS} more)"
        lines = [f"From: {self.sender}", f"To: {shown}", f"Subject: {self.subject}", f"Date: {self.date}"]
        if self.message_id:
            lines.append(f"Message-ID: {self.message_id}")
        lines.append(f"MIME part: {self.part_path}")
        lines.extend(f"Ignored attachment: {a.name or '(unnamed)'} ({a.content_type}; part {a.part_path})" for a in self.attachments[:PREFIX_ATTACHMENTS])
        if len(self.attachments) > PREFIX_ATTACHMENTS:
            lines.append(f"{len(self.attachments) - PREFIX_ATTACHMENTS} more ignored attachments")
        return "\n".join(lines) + "\n\n"
