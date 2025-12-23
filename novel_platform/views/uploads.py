from .common import (
    ALLOWED_IMAGE_TYPES,
    MAX_AVATAR_FILE_SIZE,
    MAX_COVER_FILE_SIZE,
    _save_uploaded_image,
    api_view,
    permission_classes,
    parser_classes,
    MultiPartParser,
    FormParser,
    IsAuthenticated,
    Response,
    status,
)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def upload_avatar(request):
    try:
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({'success': False, 'error': '请选择要上传的文件'}, status=status.HTTP_400_BAD_REQUEST)

        file_url = _save_uploaded_image(file_obj, 'avatars', MAX_AVATAR_FILE_SIZE)
        absolute_url = request.build_absolute_uri(file_url)

        return Response({'success': True, 'url': absolute_url, 'relative_url': file_url})

    except ValueError as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception:
        return Response({'success': False, 'error': '上传失败，请稍后重试'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def upload_cover(request):
    try:
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({'success': False, 'error': '请选择要上传的文件'}, status=status.HTTP_400_BAD_REQUEST)

        file_url = _save_uploaded_image(file_obj, 'covers', MAX_COVER_FILE_SIZE)
        absolute_url = request.build_absolute_uri(file_url)

        return Response({'success': True, 'url': absolute_url, 'relative_url': file_url})

    except ValueError as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception:
        return Response({'success': False, 'error': '上传失败，请稍后重试'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
