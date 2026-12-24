"""The database connection form, shared by "Add a data source" and editing one.

Built from ordinary widgets rather than ``st.form`` so that the fields follow
the choices (password or cloud sign-in, SSH tunnel on or off) as they change.

On an existing source the form never receives stored secrets (passwords, keys,
certificates): a field left empty keeps the stored value, and "Remove" clears
it. That is what the API's ``connection`` edit expects (see merge_secrets).
"""

from ui.views.connection_form.form import connection_form

__all__ = ["connection_form"]
