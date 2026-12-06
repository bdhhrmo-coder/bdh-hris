from django.urls import path

from . import views_manage as m

app_name = "hrdocs"

urlpatterns = [
    path("manage/", m.manage_list, name="manage"),
    path("manage/add/", m.document_add, name="add"),
    path("manage/<int:pk>/", m.manage_document, name="manage_document"),
    path("manage/<int:pk>/edit/", m.document_edit, name="edit"),
    path("manage/<int:pk>/revision/", m.revision_add, name="revision_add"),
    path("manage/<int:pk>/retire/", m.document_retire, name="retire"),
    path("manage/<int:pk>/restore/", m.document_restore, name="restore"),
    path("manage/revision/<int:rev_pk>/publish/", m.revision_publish, name="publish"),
    path("manage/revision/<int:rev_pk>/withdraw/", m.revision_withdraw, name="withdraw"),
    path("manage/revision/<int:rev_pk>/file/", m.revision_file_hr, name="hr_file"),
]
