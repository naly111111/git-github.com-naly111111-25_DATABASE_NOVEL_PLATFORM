from django.urls import path
from .views import admin
from .views import bookshelf
from .views import categories
from .views import chapters
from .views import comments
from .views import messages
from .views import point_vote
from .views import profile
from .views import rankings
from .views import reading
from .views import recommendations
from .views import search
from .views import uploads
from .views import userIdentify
from .views import works

urlpatterns = [
    # 用户认证
    path('auth/register/', userIdentify.user_register, name='user_register'),
    path('auth/login/', userIdentify.user_login, name='user_login'),
    path('admin/auth/register/', userIdentify.admin_register, name='admin_register'),
    path('admin/auth/login/', userIdentify.admin_login, name='admin_login'),

    # 管理端接口
    path('admin/users/', admin.admin_list_users, name='admin_list_users'),
    path('admin/users/<int:user_id>/permissions/', admin.admin_update_user_permissions, name='admin_update_user_permissions'),
    path('admin/works/', admin.admin_list_works, name='admin_list_works'),
    path('admin/works/<int:work_id>/moderation/', admin.admin_update_work_moderation, name='admin_update_work_moderation'),
    path('admin/chapters/<int:chapter_id>/status/', admin.admin_update_chapter_status, name='admin_update_chapter_status'),
    path('admin/comments/', admin.admin_list_comments, name='admin_list_comments'),
    path('admin/comments/<int:comment_id>/', admin.admin_delete_comment, name='admin_delete_comment'),
    path('admin/action-logs/', admin.admin_list_action_logs, name='admin_list_action_logs'),
    path('admin/user-action-logs/', admin.admin_list_user_action_logs, name='admin_list_user_action_logs'),

    # profile
    path('profile/', profile.user_profile, name='user_profile'),
    path('profile/stats/', profile.user_profile_stats, name='user_profile_stats'),
    path('profile/contact/', profile.update_contact_info, name='update_contact_info'),
    path('profile/password/', profile.change_user_password, name='change_user_password'),
    path('profile/recharge/', profile.recharge_user_balance, name='recharge_user_balance'),

    # uploads
    path('uploads/avatar/', uploads.upload_avatar, name='upload_avatar'),
    path('uploads/cover/', uploads.upload_cover, name='upload_cover'),
    
    # 作品管理
    path('works/', works.get_works, name='get_works'),
    path('works/my-works/', works.get_my_works, name='get_my_works'),
    path('works/create/', works.create_work, name='create_work'),
    path('works/<int:work_id>/', works.get_work_detail, name='get_work_detail'),
    path('works/<int:work_id>/metrics/', works.get_work_metrics, name='get_work_metrics'),
    path('works/<int:work_id>/update/', works.update_work, name='update_work'),
    path('works/<int:work_id>/votes/', works.get_work_vote_records, name='get_work_vote_records'),
    # 章节管理
    path('works/<int:work_id>/chapters/', chapters.get_chapters, name='get_chapters'),
    path('works/<int:work_id>/chapters/create/', chapters.create_chapter, name='create_chapter'),
    path('works/<int:work_id>/chapters/<int:chapter_id>/', chapters.update_chapter, name='update_chapter'),
    path('works/<int:work_id>/chapters/<int:chapter_id>/delete/', chapters.delete_chapter, name='delete_chapter'),

    
    # 评论与互动
    path('works/<int:work_id>/comments/', comments.get_work_comments, name='get_work_comments'),
    path('works/<int:work_id>/comments/create/', comments.create_comment, name='create_comment'),
    path('works/<int:work_id>/comments/<int:comment_id>/like/', comments.like_comment, name='like_comment'),
    path('works/<int:work_id>/comments/<int:comment_id>/', comments.update_comment, name='update_comment'),
    path('works/<int:work_id>/comments/<int:comment_id>/delete/', comments.delete_comment, name='delete_comment'),
    
    # 分类管理
    path('categories/', categories.get_categories, name='get_categories'),
    
    # 书架
    path('bookshelf/', bookshelf.get_bookshelf, name='get_bookshelf'),
    path('bookshelf/add/', bookshelf.add_to_bookshelf, name='add_to_bookshelf'),
    path('bookshelf/remove/<int:work_id>/', bookshelf.remove_from_bookshelf, name='remove_from_bookshelf'),
    path('subscriptions/records/', bookshelf.get_user_subscription_records, name='get_user_subscription_records'),
    path('votes/records/', bookshelf.get_user_vote_records, name='get_user_vote_records'),

    path('comments/history/', bookshelf.get_comment_history, name='get_comment_history'),
    path('comments/<int:comment_id>/', bookshelf.get_comment_thread, name='get_comment_thread'),
    path('comments/<int:comment_id>/delete/', bookshelf.delete_user_comment, name='delete_user_comment'),

    
    # 阅读记录
    path('reading/history/', reading.get_reading_history, name='get_reading_history'),
    
    # 排行榜
    path('rankings/', rankings.get_rankings, name='get_rankings'),
    
    # 消息通知
    path('messages/', messages.get_messages, name='get_messages'),
    path('messages/<int:message_id>/read/', messages.mark_message_read, name='mark_message_read'),
    path('messages/mark-all-read/', messages.mark_all_messages_read, name='mark_all_messages_read'),
    path('messages/<int:message_id>/delete/', messages.delete_message, name='delete_message'),
    
    # 推荐
    path('recommendations/', recommendations.get_recommendations, name='get_recommendations'),
    path('recommendations/feedback/', recommendations.record_recommendation_feedback, name='record_recommendation_feedback'),

    # 搜索
    path('search/', search.search_works, name='search_works'),
    path('search/history/', search.get_search_history, name='get_search_history'),
    
    # 点券和投票系统
    path('works/<int:work_id>/chapters/<int:chapter_id>/subscribe/', point_vote.subscribe_chapter, name='subscribe_chapter'),
    path('points/', point_vote.get_user_points, name='get_user_points'),
    path('points/purchase/', point_vote.purchase_points, name='purchase_points'),
    path('works/<int:work_id>/vote/', point_vote.vote_work, name='vote_work'),

]
