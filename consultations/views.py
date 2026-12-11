from django.shortcuts import render

# Create your views here.

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config.exceptions import DomainError
from consultations.models import ConsultationSession
from consultations.serializers import AssignSerializer, SessionBillingSerializer, SessionCreateSerializer, SessionSerializer
from consultations.services import accept_session, assign_session, bill_due_minutes, create_session, end_session, start_session


def visible_sessions(user):
    return ConsultationSession.objects.filter(user=user) | ConsultationSession.objects.filter(provider=user)


def get_visible_session(user, session_id):
    session = visible_sessions(user).filter(pk=session_id).first()
    if session is None:
        raise DomainError("Session was not found.", "session_not_found", 404)
    return session


class SessionListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sessions = visible_sessions(request.user).distinct()
        return Response(SessionSerializer(sessions, many=True).data)

    def post(self, request):
        serializer = SessionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = create_session(request.user, **serializer.validated_data)
        return Response(SessionSerializer(session).data, status=201)


class SessionDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        return Response(SessionSerializer(get_visible_session(request.user, session_id)).data)


class SessionActionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id, action):
        if action == "assign":
            serializer = AssignSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            session = assign_session(session_id, request.user, serializer.validated_data["provider_id"])
        elif action == "accept":
            session = accept_session(session_id, request.user)
        elif action == "start":
            session = start_session(session_id, request.user)
        elif action == "end":
            session = end_session(session_id, request.user)
        elif action == "bill":
            get_visible_session(request.user, session_id)
            result = bill_due_minutes(session_id)
            return Response({"session": SessionSerializer(result["session"]).data, "charged_minutes": result["charged_minutes"]})
        else:
            raise serializers.ValidationError("Unsupported action.")
        return Response(SessionSerializer(session).data)


class SessionBillingListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        session = get_visible_session(request.user, session_id)
        return Response(SessionBillingSerializer(session.billing_records.all(), many=True).data)
