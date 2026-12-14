"""DRF API views for session creation, state transitions, and billing triggers."""

from dataclasses import asdict

from django.db.models import Q
from rest_framework import generics, permissions, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsClientUser, IsProviderUser
from billing_sessions.models import ConsultationSession
from billing_sessions.serializers import (
    ConsultationSessionSerializer,
    SessionAssignSerializer,
    SessionCreateSerializer,
)
from billing_sessions.services import (
    accept_session,
    assign_session,
    bill_all_active_sessions,
    bill_session,
    cancel_session,
    create_session,
    end_session,
    start_session,
)
from config.exceptions import ResourceNotFoundError


class SessionListCreateView(generics.ListCreateAPIView):
    """
    GET: List sessions belonging to the authenticated USER or assigned to the PROVIDER.
    POST: Create a new unassigned consultation session (USER only).
    """

    serializer_class = ConsultationSessionSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsClientUser()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        if user.is_staff:
            return ConsultationSession.objects.all()
        return ConsultationSession.objects.filter(Q(user=user) | Q(provider=user))

    def create(self, request, *args, **kwargs):
        serializer = SessionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = create_session(
            user=request.user,
            per_minute_cost=serializer.validated_data.get("per_minute_cost"),
            topic=serializer.validated_data.get("topic", ""),
        )
        return Response(
            ConsultationSessionSerializer(session).data,
            status=status.HTTP_201_CREATED,
        )


class SessionDetailView(APIView):
    """Retrieve details and billing history for a single consultation session."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, session_id: int):
        try:
            session = ConsultationSession.objects.prefetch_related("billing_records").get(
                pk=session_id
            )
        except ConsultationSession.DoesNotExist as exc:
            raise ResourceNotFoundError(f"Consultation session {session_id} was not found.") from exc

        if not (
            request.user.is_staff
            or request.user.id in (session.user_id, session.provider_id)
        ):
            raise PermissionDenied("You do not have access to this consultation session.")

        return Response(ConsultationSessionSerializer(session).data)


class SessionAssignView(APIView):
    """Assign a provider to an unassigned session (unassigned -> assigned)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_id: int):
        serializer = SessionAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = assign_session(
            session_id=session_id,
            actor=request.user,
            provider_id=serializer.validated_data["provider_id"],
            use_provider_rate=serializer.validated_data["use_provider_rate"],
        )
        return Response(ConsultationSessionSerializer(session).data)


class SessionAcceptView(APIView):
    """Provider accepts an assigned session (assigned -> accepted_by_provider)."""

    permission_classes = [IsProviderUser]

    def post(self, request, session_id: int):
        session = accept_session(session_id=session_id, provider=request.user)
        return Response(ConsultationSessionSerializer(session).data)


class SessionStartView(APIView):
    """User starts an accepted session (accepted_by_provider -> in_progress)."""

    permission_classes = [IsClientUser]

    def post(self, request, session_id: int):
        session = start_session(session_id=session_id, user=request.user)
        return Response(ConsultationSessionSerializer(session).data)


class SessionBillView(APIView):
    """Trigger synchronous per-minute billing for an active session."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_id: int):
        result = bill_session(session_id=session_id, actor=request.user)
        session = ConsultationSession.objects.prefetch_related("billing_records").get(pk=session_id)
        payload = asdict(result)
        payload["amount_charged"] = str(result.amount_charged)
        payload["total_billed"] = str(result.total_billed)
        payload["wallet_balance"] = str(result.wallet_balance)
        payload["session"] = ConsultationSessionSerializer(session).data
        return Response(payload)


class SessionEndView(APIView):
    """User or provider ends an active session (in_progress -> completed)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_id: int):
        session, _billing_result = end_session(session_id=session_id, actor=request.user)
        return Response(ConsultationSessionSerializer(session).data)


class SessionCancelView(APIView):
    """Cancel a session prior to start (unassigned/assigned/accepted_by_provider -> cancelled)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_id: int):
        session = cancel_session(session_id=session_id, actor=request.user)
        return Response(ConsultationSessionSerializer(session).data)


class BillActiveSessionsView(APIView):
    """Synchronous batch endpoint to bill all currently active sessions."""

    permission_classes = [permissions.IsAdminUser]

    def post(self, request):
        results = bill_all_active_sessions()
        serialized = []
        for item in results:
            entry = asdict(item)
            entry["amount_charged"] = str(item.amount_charged)
            entry["total_billed"] = str(item.total_billed)
            entry["wallet_balance"] = str(item.wallet_balance)
            serialized.append(entry)
        return Response({"processed_sessions": len(serialized), "results": serialized})
