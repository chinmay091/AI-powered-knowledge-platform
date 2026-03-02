from .models import User
from django.contrib.auth import authenticate
from rest_framework import serializers
from rest_framework.validators import UniqueValidator
from rest_framework_simplejwt.tokens import RefreshToken

class RegisterSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        required=True,
        validators=[UniqueValidator(queryset=User.objects.all(), message="Email already exists")]
        )
    
    class Meta:
        model = User
        fields = ['username', 'email', 'password']
        extra_kwargs = {
            'password': { 'write_only': True }
        }

    def create(self, validated_data):
        user = User.objects.create_user(
            username = validated_data['username'],
            email = validated_data['email'],
            password = validated_data['password']
        )

        return user

class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(required=True)
    password = serializers.CharField(required=True)

    def validate(self, payload):
        username = payload.get('username')
        password = payload.get('password')

        if username and password:
            user = authenticate(username=username, password=password)
            if not user:
                raise serializers.ValidationError('Invalid credentials')
            else:
                payload['user'] = user
        else:
            raise serializers.ValidationError('Must provide username and password')

        return payload

class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=True)

    def validate(self, payload):
        refresh = payload.get('refresh')

        if not refresh:
            raise serializers.ValidationError('Refresh token is required')

        try:
            token = RefreshToken(refresh)
        except Exception as e:
            raise serializers.ValidationError('Invalid refresh token')

        token.blacklist()
        return payload

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'date_joined']
        read_only_fields = ['date_joined']
    
class TokenRefreshSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=True)

    def validate(self, payload):
        refresh = payload.get('refresh')

        if not refresh:
            raise serializers.ValidationError('Refresh token is required')

        try:
            token = RefreshToken(refresh)
        except Exception as e:
            raise serializers.ValidationError('Invalid refresh token')

        payload['access'] = str(token.access_token)
        return payload