from rest_framework import serializers
from .models import Workspace, WorkspaceMember, Role


class WorkspaceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Workspace
        fields = ['id', 'name', 'slug', 'description', 'created_at', 'updated_at', 'created_by']
        read_only_fields = ['id', 'created_at', 'updated_at', 'created_by']

    def create(self, validated_data):
        user = self.context['request'].user
        workspace = Workspace.objects.create(
            created_by=user,
            updated_by=user,
            **validated_data
        )

        # Auto-add creator as OWNER
        WorkspaceMember.objects.create(
            workspace=workspace,
            user=user,
            role=Role.OWNER
        )

        return workspace

    def update(self, instance, validated_data):
        user = self.context['request'].user
        validated_data['updated_by'] = user
        return super().update(instance, validated_data)


class WorkspaceMemberSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.CharField(source='user.email', read_only=True)

    class Meta:
        model = WorkspaceMember
        fields = ['id', 'username', 'email', 'role', 'created_at']
        read_only_fields = ['id', 'created_at']


class AddMemberSerializer(serializers.Serializer):
    username = serializers.CharField(required=True)
    role = serializers.ChoiceField(choices=Role.choices, default=Role.MEMBER)
