import base64


class GmailClient:
    """Тонкая обёртка над Gmail API (только чтение)."""

    def __init__(self, service):
        self.service = service

    def list_message_ids(self, query: str, max_results: int) -> list[str]:
        ids: list[str] = []
        page_token = None
        while len(ids) < max_results:
            resp = (
                self.service.users()
                .messages()
                .list(
                    userId="me",
                    q=query,
                    maxResults=min(100, max_results - len(ids)),
                    pageToken=page_token,
                )
                .execute()
            )
            ids.extend(m["id"] for m in resp.get("messages", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return ids[:max_results]

    def get_message(self, message_id: str) -> dict:
        return (
            self.service.users().messages().get(userId="me", id=message_id, format="full").execute()
        )

    def get_attachment(self, message_id: str, attachment_id: str) -> bytes:
        resp = (
            self.service.users()
            .messages()
            .attachments()
            .get(userId="me", messageId=message_id, id=attachment_id)
            .execute()
        )
        data = resp["data"]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
