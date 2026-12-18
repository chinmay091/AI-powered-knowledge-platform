import time
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import get_object_or_404

from .serializers import QuerySerializer
from .models import QueryLog
from .services.retriever import Retriever
from .services.prompt_builder import PromptBuilder
from .services.generator import Generator
from .services.validator import ResponseValidator
from workspace.models import Workspace, WorkspaceMember


class QueryView(APIView):
    """POST: Ask a question against a workspace's documents."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = QuerySerializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                "message": "Invalid query",
                "errors": serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        question = serializer.validated_data['question']
        workspace_id = str(serializer.validated_data['workspace_id'])
        top_k = serializer.validated_data.get('top_k', 5)

        # Verify workspace membership
        workspace = get_object_or_404(Workspace, id=workspace_id)
        if not WorkspaceMember.objects.filter(workspace=workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)

        total_start = time.time()

        # Step 1: Retrieve relevant chunks from Qdrant
        retriever = Retriever()
        retrieval_result = retriever.search(question, workspace_id, top_k=top_k)
        chunks = retrieval_result['chunks']

        if not chunks:
            return Response({
                "answer": "No relevant documents found for your question in this workspace.",
                "sources": [],
                "timing": {"retrieval_ms": retrieval_result['time_ms'], "generation_ms": 0, "total_ms": 0}
            }, status=status.HTTP_200_OK)

        # Step 2: Build the prompt
        prompt_builder = PromptBuilder()
        prompt = prompt_builder.build(question, chunks)
        system_prompt = prompt_builder.get_system_prompt()

        # Step 3: Generate answer via Gemini
        generator = Generator()
        generation_result = generator.generate(prompt, system_prompt)
        # Step 4: Validate the response
        validator = ResponseValidator()
        validation = validator.validate(
            answer=generation_result['answer'],
            context_chunks=chunks,
            workspace_id=workspace_id,
        )

        total_ms = int((time.time() - total_start) * 1000)

        # Build source list
        sources = []
        seen = set()
        for chunk in chunks:
            doc_id = chunk['document_id']
            if doc_id not in seen:
                sources.append({
                    "document_id": doc_id,
                    "filename": chunk['filename'],
                    "relevance": round(chunk['score'], 3),
                })
                seen.add(doc_id)

        # Log the query
        QueryLog.objects.create(
            workspace=workspace,
            user=request.user,
            question=question,
            retrieved_chunks=[
                {"chunk_index": c['chunk_index'], "score": c['score'], "document_id": c['document_id']}
                for c in chunks
            ],
            context_text=prompt,
            answer=generation_result['answer'],
            sources=sources,
            retrieval_time_ms=retrieval_result['time_ms'],
            generation_time_ms=generation_result['time_ms'],
            total_time_ms=total_ms,
        )

        return Response({
            "answer": generation_result['answer'],
            "sources": sources,
            "confidence": validation['confidence'],
            "validation": {
                "grounded": validation['grounded'],
                "issues": validation['issues'],
            },
            "timing": {
                "retrieval_ms": retrieval_result['time_ms'],
                "generation_ms": generation_result['time_ms'],
                "total_ms": total_ms,
            }
        }, status=status.HTTP_200_OK)


class RetrieveView(APIView):
    """POST: Hybrid retrieval only, no answer generation. Used by the load tests."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = QuerySerializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                "message": "Invalid query",
                "errors": serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        workspace_id = str(serializer.validated_data['workspace_id'])

        # Verify workspace membership
        workspace = get_object_or_404(Workspace, id=workspace_id)
        if not WorkspaceMember.objects.filter(workspace=workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)

        result = Retriever().search(
            serializer.validated_data['question'], workspace_id, top_k=serializer.validated_data.get('top_k', 5)
        )
        return Response(result, status=status.HTTP_200_OK)
