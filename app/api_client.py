"""HTTP client wrapper for communicating with the FastAPI KYC backend."""

from typing import Any, Optional

import httpx

from src.config import get_settings


class ApiClientError(RuntimeError):
    """Raised when the FastAPI backend is unreachable or returns an error."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class KYCApiClient:
    """Thin HTTP client connecting the Streamlit frontend to FastAPI."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_sec: float = 30.0,
        transport: Optional[httpx.BaseTransport] = None,
        client: Optional[httpx.Client] = None,
        token: Optional[str] = None,
    ) -> None:
        resolved_url = (base_url or get_settings().api_base_url).rstrip("/")
        self.base_url = resolved_url
        self.timeout_sec = timeout_sec
        self._transport = transport
        self._external_client = client
        self.token = token

    def set_token(self, token: Optional[str]) -> None:
        """Update the Bearer session token used on subsequent requests."""
        self.token = token

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        """Execute an HTTP request and translate transport/HTTP errors cleanly."""
        headers = dict(kwargs.pop("headers", {}) or {})
        if self.token and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {self.token}"

        try:
            if self._external_client is not None:
                response = self._external_client.request(
                    method, path, headers=headers, **kwargs
                )
            else:
                with httpx.Client(
                    base_url=self.base_url,
                    timeout=self.timeout_sec,
                    transport=self._transport,
                ) as client:
                    response = client.request(method, path, headers=headers, **kwargs)
        except httpx.RequestError as exc:
            raise ApiClientError(
                f"Cannot reach FastAPI backend at {self.base_url}: {exc}"
            ) from exc

        if response.status_code >= 400:
            detail = f"Backend returned HTTP {response.status_code}"
            try:
                payload = response.json()
                if isinstance(payload, dict) and payload.get("detail"):
                    detail = str(payload["detail"])
            except Exception:
                pass
            raise ApiClientError(detail, status_code=response.status_code)

        return response.json()

    def get_health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def list_public_samples(self) -> dict[str, Any]:
        return self._request("GET", "/public/samples")

    def process_public_sample(
        self,
        sample_name: str,
        enable_advanced_preprocessing: Optional[bool] = None,
        confidence_threshold: Optional[float] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"sample_name": sample_name}
        if enable_advanced_preprocessing is not None:
            payload["enable_advanced_preprocessing"] = enable_advanced_preprocessing
        if confidence_threshold is not None:
            payload["confidence_threshold"] = confidence_threshold
        return self._request("POST", "/public/process-sample", json=payload)

    def login(self, username: str, password: str) -> dict[str, Any]:
        result = self._request(
            "POST",
            "/auth/login",
            json={"username": username, "password": password},
        )
        self.token = result.get("access_token")
        return result

    def logout(self) -> dict[str, Any]:
        try:
            return self._request("POST", "/auth/logout")
        finally:
            self.token = None

    def get_me(self) -> dict[str, Any]:
        return self._request("GET", "/auth/me")

    def process_document(
        self,
        file_bytes: bytes,
        filename: str,
        content_type: str = "application/octet-stream",
        enable_advanced_preprocessing: Optional[bool] = None,
        confidence_threshold: Optional[float] = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if enable_advanced_preprocessing is not None:
            params["enable_advanced_preprocessing"] = enable_advanced_preprocessing
        if confidence_threshold is not None:
            params["confidence_threshold"] = confidence_threshold

        return self._request(
            "POST",
            "/process",
            params=params,
            files={"file": (filename, file_bytes, content_type)},
        )

    def list_documents(
        self,
        processing_status: Optional[str] = None,
        review_status: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if processing_status:
            params["processing_status"] = processing_status
        if review_status:
            params["review_status"] = review_status
        return self._request("GET", "/documents", params=params)

    def get_document(self, document_id: str) -> dict[str, Any]:
        return self._request("GET", f"/documents/{document_id}")

    def get_review_queue(self, limit: int = 50) -> dict[str, Any]:
        return self._request("GET", "/review-queue", params={"limit": limit})

    def submit_review(
        self,
        document_id: str,
        field_name: str,
        action: str,
        corrected_value: Optional[str] = None,
        comment: str = "",
    ) -> dict[str, Any]:
        payload = {
            "field_name": field_name,
            "action": action,
            "corrected_value": corrected_value,
            "comment": comment,
        }
        return self._request("POST", f"/documents/{document_id}/review", json=payload)

    def get_metrics(self) -> dict[str, Any]:
        return self._request("GET", "/metrics")

    def get_audit_logs(
        self, document_id: Optional[str] = None, limit: int = 100
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if document_id:
            params["document_id"] = document_id
        return self._request("GET", "/audit-logs", params=params)
