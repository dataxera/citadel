# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import enum
from typing import Any, Dict, List, Union, Type
from pydantic import BaseModel
from ..util import redefine_model
from ..registry import SERVICE_REGISTRY
from ..model import NamedBase


class FormHandlerMixin:
    """
    Mixin for services that handle form generation and field metadata.
    """

    @classmethod
    def schema_class(cls) -> Type[NamedBase]:
        """
        This function provide schema class for use in forms. By default it will use model class.
        Override this if you need to use a different schema in forms
        """
        return cls.model_class()

    @classmethod
    def createmodel_class(cls) -> Type[BaseModel]:
        """
        This function provide a Pydantic model based on schema class,
        with internal fields and immutable fields removed
        for use in create view/operation
        """
        model_class = cls.model_class()
        schema_class = cls.schema_class()
        return redefine_model(
            f"Create {model_class.__name__}",
            schema_class,
            exclude=cls.internal_fields(),
        )

    @classmethod
    def updatemodel_class(cls) -> Type[BaseModel]:
        """
        This function provide a Pydantic model based on schema class,
        with internal fields removed for use in update view/operation.
        Immutable fields are included so they can be validated and checked for changes.
        """
        model_class = cls.model_class()
        schema_class = cls.schema_class()
        return redefine_model(
            f"Update {model_class.__name__}",
            schema_class,
            exclude=cls.internal_fields(),
            optional=["__ALL__"],
        )

    @classmethod
    def internal_fields(cls) -> List[str]:
        # fields that are internal to the system , can be exposed to the user, but user should
        # not be able to set or change the values of this field.
        return ["uuid", "id", "created", "modified"]

    @classmethod
    def hidden_fields(cls) -> List[str]:
        return ["uuid"]

    @classmethod
    def noninheritable_fields(cls) -> List[str]:
        return ["uuid", "modified", "deleted"]

    @classmethod
    def immutable_fields(cls) -> List[str]:
        # fields that can't be updated after object has been created
        return ["name"]

    @classmethod
    def widgets(cls) -> Dict[str, Any]:
        """
        Override this to manually define or override widgets.
        """
        return {}

    @classmethod
    def get_widgets(cls) -> Dict[str, Any]:
        """
        Infer widgets from model fields (relationships and enums).
        """
        widgets = {}
        model_class = cls.model_class()

        for name, field in model_class.model_fields.items():
            # Default metadata
            field_metadata = {
                "order": 100 + list(model_class.model_fields.keys()).index(name),
                "column_span": 2,
            }

            # Check for foreign keys in FieldInfo
            if (
                hasattr(field, "foreign_key")
                and field.foreign_key
                and isinstance(field.foreign_key, str)
            ):
                table_name = field.foreign_key.split(".")[0]
                if table_name in SERVICE_REGISTRY:
                    target_svc = SERVICE_REGISTRY[table_name]
                    field_metadata.update(
                        {
                            "type": "relationship",
                            "endpoint": f"/api/v1{target_svc.service_path()}",
                            "field": "id",
                        }
                    )

            # Handle Enums
            annotation = field.annotation
            # Handle Optional[Enum]
            if hasattr(annotation, "__origin__") and annotation.__origin__ is Union:
                args = annotation.__args__
                for arg in args:
                    if (
                        isinstance(arg, type)
                        and issubclass(arg, enum.Enum)
                        and arg is not type(None)
                    ):
                        annotation = arg
                        break

            if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
                options = []
                for item in annotation:
                    label = item.value.replace("-", " ").replace("_", " ").title()
                    options.append({"value": item.value, "label": label})
                field_metadata.update(
                    {
                        "type": "select",
                        "options": options,
                    }
                )

            # Preferred Defaults
            if name == "project_id":
                field_metadata.update({"order": 0, "column_span": 1})
            elif name == "name":
                field_metadata.update({"order": 1, "column_span": 1})
            elif name == "title":
                field_metadata.update({"order": 2, "column_span": 2})
            elif name == "description":
                field_metadata.update({"order": 3, "column_span": 2})

            # Ensure 'type' is present if we are adding it to widgets
            if name in ["project_id", "name", "title", "description"]:
                if "type" not in field_metadata:
                    field_metadata["type"] = "text"
                widgets[name] = field_metadata
            elif "type" in field_metadata:
                widgets[name] = field_metadata

        # Merge with manual widgets
        manual_widgets = cls.widgets()
        for name, meta in manual_widgets.items():
            if name in widgets:
                widgets[name].update(meta)
            else:
                # If not in inferred widgets, we still need basic order/span if missing
                if "order" not in meta:
                    meta["order"] = 999
                if "column_span" not in meta:
                    meta["column_span"] = 2
                widgets[name] = meta

        # Post-process for labels, especially relationship fields ending with ID
        for name, meta in widgets.items():
            if meta.get("type") == "relationship" and "label" not in meta:
                label_text = name
                for suffix in ["_ids", "_id", "ids", "id"]:
                    if label_text.lower().endswith(suffix):
                        label_text = label_text[: -len(suffix)]
                        break
                label_text = label_text.replace("_", " ").strip()
                label_text = label_text.title()
                # Fix common acronyms
                label_text = (
                    label_text.replace("K8s", "K8S")
                    .replace("Db", "DB")
                    .replace("Url", "URL")
                )
                meta["label"] = label_text

        return widgets

    @classmethod
    def fieldsets(cls) -> List[Dict[str, Any]]:
        """
        Override this to define form fieldsets/tabs for grouping fields.
        Each entry should contain 'id' and 'label', and optionally 'description',
        'order', and 'fields'.
        """
        return []

    @classmethod
    def get_fieldsets(cls) -> List[Dict[str, Any]]:
        """
        Build normalized, ordered fieldsets by merging cls.fieldsets() with
        any 'fieldset' assignments declared on cls.get_widgets().
        """
        raw_fieldsets = cls.fieldsets()
        if not raw_fieldsets:
            return []

        widgets = cls.get_widgets()
        normalized: List[Dict[str, Any]] = []
        by_id: Dict[str, Dict[str, Any]] = {}

        for idx, fs in enumerate(raw_fieldsets):
            fs_id = fs["id"]
            entry: Dict[str, Any] = {
                "id": fs_id,
                "label": fs.get("label", fs_id.replace("_", " ").title()),
                "description": fs.get("description"),
                "order": fs.get("order", idx),
                "fields": list(dict.fromkeys(fs.get("fields") or [])),
            }
            normalized.append(entry)
            by_id[fs_id] = entry

        # Merge widget-level 'fieldset' assignments in widget order
        sorted_widgets = sorted(
            widgets.items(),
            key=lambda item: item[1].get("order", 999),
        )
        for field_name, meta in sorted_widgets:
            fs_id = meta.get("fieldset")
            if fs_id and fs_id in by_id and field_name not in by_id[fs_id]["fields"]:
                by_id[fs_id]["fields"].append(field_name)

        normalized.sort(key=lambda fs: fs["order"])
        return normalized
